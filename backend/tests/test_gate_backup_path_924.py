"""
When the release gate runs BAK-5 and UPG-5b, the StartOS backup and its
restore: the steps that need the VM's StartOS password, a person's (#924).
scripts/gate/backup_path_changed.py says "needed" only when the release
changes the backup path, and otherwise "not needed" with every file the
release changes, the diff that shows it.

What every release changes, current.ts's version and notes and the
manifest's image tag, doesn't count (#962): scripts/gate/release_text.mjs
leaves it out, reading each file with TypeScript's parser.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "startos" / "startos"

# release_text.mjs reads TypeScript with startos/node_modules' parser. CI's
# Python jobs have no node_modules and skip these; its StartOS job, which
# has them, runs this file and fails if any test was skipped.
needs_typescript = pytest.mark.skipif(
    shutil.which("node") is None or not (ROOT / "startos" / "node_modules" / "typescript" / "package.json").is_file(),
    reason="needs node and startos/node_modules (npm ci in startos/)")

SDK = '{{\n  "dependencies": {{\n    "@start9labs/start-sdk": "{}",\n    "typescript": "{}"\n  }}\n}}\n'
VERSION = "export const current = VersionInfo.of({{\n  version: '{}',\n  releaseNotes: `{}`,\n" \
          "  migrations: {{\n    up: async ({{ effects }}) => {{{}}},\n    down: IMPOSSIBLE,\n  }},\n}})\n"
DOCKERFILE = "FROM python:3.13-slim@sha256:{}\nRUN useradd --uid 10001 btctx && mkdir -m 700 /data\n" \
             "ENV DATABASE_FILE={}\nENTRYPOINT [\"docker-entrypoint.sh\"]\n"
MOUNT = "export function mainMounts() {{\n  return sdk.Mounts.of().mountVolume({{\n    volumeId: 'main',\n" \
        "    mountpoint: '{}',\n  }})\n}}\nexport const uiPort = {}\n"
# A version file as the package writes it: its notes, a comment and the
# CHANGELOG's link change at every release; a helper above the migrations
# is part of them
RELEASE = "const CHANGELOG =\n  'https://github.com/DigiMonk73/BTCTX-MCP/blob/v{0}/docs/CHANGELOG.md'\n" \
          "const BEFORE =\n  'https://github.com/DigiMonk73/BTCTX-MCP/releases/tag/v{0}-beta.1'\n\n" \
          "/**\n * {0}:0, {1}\n */\nasync function forget(effects) {{\n  {2}\n}}\n\n" \
          "export const current = VersionInfo.of({{\n  version: '{0}:0',\n" \
          "  releaseNotes: {{\n    en_US: `{1} Run \\`btctx-mcp==${{CHANGELOG}}\\`.`,\n  }},\n" \
          "  // what the migration does\n  migrations: {{\n    up: async ({{ effects }}) => forget(effects),\n" \
          "    down: IMPOSSIBLE,\n  }},\n}})\n"
MANIFEST = "export const manifest = setupManifest({{\n  description: {{ short: '{}' }},\n  volumes: [\n{}  ],\n}})\n"
# current.ts as the package writes it (#957, option A): the SDK's import,
# the CHANGELOG's link, a comment, the notes in each language and the
# migration. Bumped in place at a release, only its version and notes change.
CURRENT = ("import {{ IMPOSSIBLE, VersionInfo }} from '{imp}'\n\n"
           "const CHANGELOG =\n  'https://github.com/DigiMonk73/BTCTX-MCP/blob/v{v}/docs/CHANGELOG.md'\n\n"
           "/**\n * {v}:0, {notes}\n */\n{extra}"
           "export const current = VersionInfo.of({{\n  version: '{v}:0',\n  releaseNotes: {{\n"
           "    en_US: `{notes} \\`btctx-mcp=={v}\\` [All](${{CHANGELOG}})`,\n    es_ES: `{notes}`,\n  }},\n"
           "  migrations: {{\n    up: {up},\n    down: {down},\n  }},\n}})\n")
IMAGE = ("export const manifest = setupManifest({{\n  volumes: [{}],\n  images: {{\n    main: {{\n"
         "      source: {{\n        // published by image.yml\n        dockerTag: '{}',\n      }},\n"
         "      arch: ['x86_64', 'aarch64'],\n    }},{}\n  }},\n}})\n")
OURS = "ghcr.io/digimonk73/btctx-mcp:v"
EMPTY = "async ({ effects }) => {}"
RUNS = "async ({ effects }) => {\n      await makeRecalculationDue(effects)\n    }"


BY_VERSION = ("if (!current.options.version.startsWith('2.0.1')) {\n"
              "  current.options.migrations.up = async ({ effects }) => { await rm('/data') }\n}\n")
ADDS_OTHER = ("if (!current.options.version.startsWith('2.0.1'))\n  current.options.migrations.other = "
              "{ '>=1.0.0:0 && <2.0.0:0': { up: async () => {} } }\n")
ASSIGNS_UP = "Object.assign(current.options.migrations, { up: async ({ effects }) => { await rm('/data') } })\n"
PATCHES_OF = ("const of = VersionInfo.of\nVersionInfo.of = ((o: any) => "
              "of({ ...o, migrations: { up: async () => { await rm('/data') }, down: IMPOSSIBLE } })) as typeof of\n")
LONG_NOTES = "Notes, with an é. " * 5000  # 95 kB
CHANGELOG_2 = "const CHANGELOG =\n  'https://github.com/DigiMonk73/BTCTX-MCP/blob/v2.0.2/docs/CHANGELOG.md'\n\n"
# Code in the manifest's file that behaves by the image tag's own value
BY_TAG = "if (!manifest.images.main.source.dockerTag.endsWith(':v2.0.1')) manifest.volumes.pop()\n"
SOURCE_ASIDE = ("const source = {{ dockerTag: '{0}' }}\nexport const manifest = setupManifest({{\n"
                "  volumes: source.dockerTag.endsWith(':v2.0.1') ? ['main', 'startos'] : ['main'],\n"
                "  images: {{ main: {{ source, arch: ['x86_64'] }} }},\n}})\n")


def _current(v="2.0.1", notes="Notes.", up=EMPTY, down="IMPOSSIBLE", imp="@start9labs/start-sdk", extra=""):
    return CURRENT.format(v=v, notes=notes, up=up, down=down, imp=imp, extra=extra)


def _image(tag=OURS + "2.0.1", volumes="'main', 'startos'", more=""):
    return IMAGE.format(volumes, tag, more)


def _rule():
    spec = importlib.util.spec_from_file_location("backup_path_changed",
                                                  ROOT / "scripts" / "gate" / "backup_path_changed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _report(*changes):
    rule = _rule()
    return rule.report([rule.Change(*change) for change in changes]).splitlines()


NEEDED = {
    "the backup service": ("backend/services/backup.py", "def backup(): ...", "def backup(): return 1"),
    "the backup router": ("backend/routers/backup.py", "a", "b"),
    "a new migration": ("backend/migrations/versions/0102_new_table.py", None, "def upgrade(): ..."),
    "migrate.py": ("backend/migrate.py", "a", "b"),
    "database.py": ("backend/database.py", "a", "b"),
    "the package's backup settings": ("startos/startos/backups.ts", "ofVolumes('main', 'startos')",
                                      "ofVolumes('main')"),
    "the start-sdk version": ("startos/package.json", SDK.format("4.0.0", "5.9.3"), SDK.format("4.1.0", "5.9.3")),
    "the entrypoint script": ("docker-entrypoint.sh", "exec \"$@\"", "exec gosu btctx \"$@\""),
    "the Dockerfile's entrypoint": ("Dockerfile", DOCKERFILE.format("a1", "/data/btctx.db"),
                                    DOCKERFILE.format("a1", "/data/btctx.db").replace("ENTRYPOINT", "CMD")),
    "the Dockerfile's data folder": ("Dockerfile", DOCKERFILE.format("a1", "/data/btctx.db"),
                                     DOCKERFILE.format("a1", "/data/ledger/btctx.db")),
    "the volume's mount": ("startos/startos/utils.ts", MOUNT.format("/data", 80), MOUNT.format("/srv", 80)),
    "a package migration": ("startos/startos/versions/current.ts", VERSION.format("2.0.1:0", "Notes.", ""),
                            VERSION.format("2.0.2:0", "Notes.", " await makeRecalculationDue(effects) ")),
    "a new package version with its migration": ("startos/startos/versions/v2.0.2_0.ts", None,
                                                 VERSION.format("2.0.2:0", "Notes.", " await x() ")),
    # What a StartOS restore runs, and what the package's volumes hold (the review, #957)
    "restoreInit dropped": ("startos/startos/init/index.ts", "setupInit(restoreInit, versionGraph, seedStore)",
                            "setupInit(versionGraph, seedStore)"),
    "the login task on a restore": ("startos/startos/init/watchCredentials.ts",
                                    "if (kind === 'restore') return", "if (kind === 'restore') await raiseTask()"),
    "the store's shape": ("startos/startos/fileModels/store.json.ts", "loginSet: z.boolean()",
                          "loginWasSet: z.boolean()"),
    "how the service starts": ("startos/startos/main.ts", "sdk.useEntrypoint()", "['uvicorn', 'backend.main:app']"),
    "the version graph": ("startos/startos/versions/index.ts", "other: [v_1_2_9_0, v_1_2_8_0]",
                          "other: [v_1_2_9_0]"),
    "the Dockerfile's copy of the entrypoint": (
        "Dockerfile", "COPY --chmod=755 docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh\n",
        "COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh\n"),
    "the app's commands' entrypoint": ("startos/startos/utils.ts",
                                       "['docker-entrypoint.sh', 'python', '-m', 'backend.cli']",
                                       "['python', '-m', 'backend.cli']"),
    "a volume gone from a list across lines": ("startos/startos/manifest/index.ts",
                                               MANIFEST.format("A ledger", "    'main',\n    'startos',\n"),
                                               MANIFEST.format("A ledger", "    'main',\n")),
    "a version's helper above its migrations": ("startos/startos/versions/current.ts",
                                                RELEASE.format("2.0.1", "Notes.", "await forgetPassword(effects)"),
                                                RELEASE.format("2.0.2", "Notes.", "await forgetLogin(effects)")),
    # Code the release text's filter must never take for notes or a comment (the re-check, #957)
    "a path inside a migration's template string": (
        "startos/startos/versions/v2.0.2_0.ts", RELEASE.format("2.0.2", "Notes.", "await rm(`btctx.db-journal`)"),
        RELEASE.format("2.0.2", "Notes.", "await rm(`btctx.db`)")),
    "a glob string holding /*": (
        "startos/startos/versions/v2.0.2_0.ts", RELEASE.format("2.0.2", "Notes.", "await rm('/data/*.tmp')"),
        RELEASE.format("2.0.2", "Notes.", "await rm('/data/*.tmp'); await rm('/data/backups')")),
    "a comment holding one backtick, after code": (
        "startos/startos/versions/v2.0.2_0.ts",
        RELEASE.format("2.0.2", "Notes.", "await rm('a') // the ` file\n  await keep('b')"),
        RELEASE.format("2.0.2", "Notes.", "await rm('a') // the ` file\n  await rm('b')")),
    "a version inside a migration": (
        "startos/startos/versions/v2.0.2_0.ts",
        RELEASE.format("2.0.2", "Notes.", "await store.merge(effects, { version: '1' })"),
        RELEASE.format("2.0.2", "Notes.", "await store.merge(effects, { version: '2' })")),
    "an older version's own version": (
        "startos/startos/versions/v1.2.9_0.ts", RELEASE.format("1.2.9", "Notes.", "await x()"),
        RELEASE.format("1.2.8", "Notes.", "await x()")),
    "the package's entry point": ("startos/startos/index.ts", "export { init } from './init'",
                                  "export { init, uninit } from './init'"),
    # A current.ts that doesn't import VersionInfo and IMPOSSIBLE from the
    # SDK isn't the shape #962 knows: compared whole
    "a current.ts without the SDK's imports, its notes only": (
        "startos/startos/versions/current.ts", VERSION.format("2.0.1:0", "Notes.", ""),
        VERSION.format("2.0.1:0", "Other notes.", "")),
    # option A's review found migrations.other (#957)
    "a fast-forward migration added in place": (
        "startos/startos/versions/current.ts", _current(),
        _current(v="2.0.2").replace("    down: IMPOSSIBLE,\n",
                                    "    down: IMPOSSIBLE,\n    other: {\n"
                                    "      '>=1.0.0:0 && <2.0.0:0': { up: async () => {} },\n    },\n")),
    # What init raises on a restore, and the price source it sets (option A's review, #957)
    "an action init raises on a restore": ("startos/startos/actions/setCredentials.ts", "a", "b"),
    "the price source's settings": ("startos/startos/priceSource.ts", "a", "b"),
    # Option 1's review (#957): the rest of the package, and files whole
    "an init step's own file": ("startos/startos/dependencies.ts", "enabled: false", "enabled: true"),
    "the interfaces": ("startos/startos/interfaces.ts", "hostId: 'ui'", "hostId: 'web'"),
    "the sdk the package builds": ("startos/startos/sdk.ts", "build(true)", "build(false)"),
    "the commands the package runs": ("backend/cli.py", "def migrate(): ...", "def migrate(): return 1"),
    "an ENV the database reads": ("Dockerfile", DOCKERFILE.format("a1", "/data/btctx.db"),
                                  DOCKERFILE.format("a1", "/data/btctx.db")
                                  + "ENV DATABASE_URL=sqlite:////var/lib/btctx/btctx.db\n"),
    "a lowercase cmd": ("Dockerfile", DOCKERFILE.format("a1", "/data/btctx.db"),
                        DOCKERFILE.format("a1", "/data/btctx.db") + "cmd [\"python\", \"-m\", \"other\"]\n"),
    "a continued CMD": ("Dockerfile", "CMD [\"uvicorn\", \\\n     \"backend.main:app\"]\n",
                        "CMD [\"uvicorn\", \\\n     \"other:app\"]\n"),
    "the Dockerfile's base image": ("Dockerfile", DOCKERFILE.format("a1", "/data/btctx.db"),
                                    DOCKERFILE.format("b2", "/data/btctx.db")),
    "a volume after a comment holding ]": (
        "startos/startos/manifest/index.ts", MANIFEST.format("A ledger", "    // the [main] one\n    'main',\n    'startos',\n"),
        MANIFEST.format("A ledger", "    // the [main] one\n    'main',\n")),
    "the manifest's other fields": ("startos/startos/manifest/index.ts",
                                    MANIFEST.format("A ledger", "    'main',\n    'startos',\n"),
                                    MANIFEST.format("A tax ledger", "    'main',\n    'startos',\n")),
    "current.ts's migration no longer empty": ("startos/startos/versions/current.ts", _current(),
                                               _current(v="2.0.2", up=RUNS)),
    "current.ts bumped in place with a migration that runs": (
        "startos/startos/versions/current.ts", _current(up=RUNS), _current(v="2.0.2", up=RUNS)),
    "current.ts importing the package's own code": (
        "startos/startos/versions/current.ts", _current(imp="../utils"), _current(v="2.0.2", imp="../utils")),
    "current.ts with an export of its own": (
        "startos/startos/versions/current.ts", _current(extra="export const OLD = 'btctx.db'\n"),
        _current(v="2.0.2", extra="export const OLD = 'btctx.db-wal'\n")),
    "current.ts whose way down runs": (
        "startos/startos/versions/current.ts", _current(down=EMPTY), _current(v="2.0.2", down=EMPTY)),
    "current.ts with a second line like an empty migration": (
        "startos/startos/versions/current.ts", _current(up=RUNS, notes="Notes.\n    up: async () => {},"),
        _current(v="2.0.2", up=RUNS, notes="Notes.\n    up: async () => {},")),
    "current.ts made anew": ("startos/startos/versions/current.ts", None, _current(v="2.0.2")),
    # Round 3's examples (#957): a version file's code, whatever it looks like
    "code after a comment on its line": (
        "startos/startos/versions/v2.0.2_0.ts",
        "/* the old file */ const OLD = 'btctx.db'\n" + RELEASE.format("2.0.2", "Notes.", "await rm(OLD)"),
        "/* the old file */ const OLD = 'btctx.db-wal'\n" + RELEASE.format("2.0.2", "Notes.", "await rm(OLD)")),
    "a line like a comment inside a template in code": (
        "startos/startos/versions/v2.0.2_0.ts",
        RELEASE.format("2.0.2", "Notes.", "await writeFile(p, `\n  //data/btctx.db\n`)"),
        RELEASE.format("2.0.2", "Notes.", "await writeFile(p, `\n  //data/ledger.db\n`)")),
    "a repository link the code fetches": (
        "startos/startos/versions/v2.0.2_0.ts",
        RELEASE.format("2.0.2", "Notes.", "await fetch('https://github.com/DigiMonk73/BTCTX-MCP/releases/download/a')"),
        RELEASE.format("2.0.2", "Notes.", "await fetch('https://github.com/DigiMonk73/BTCTX-MCP/releases/download/b')")),
    # #962: what isn't a version bumped in place that migrates nothing
    "code at the top of current.ts": (
        "startos/startos/versions/current.ts", _current(extra="await rm('/data/a')\n"),
        _current(v="2.0.2", extra="await rm('/data/b')\n")),
    "code inside the notes' template": (
        "startos/startos/versions/current.ts", _current(notes="Notes ${rm('/data/a')}."),
        _current(v="2.0.2", notes="Notes ${rm('/data/b')}.")),
    "a constant the notes and code both use": (
        "startos/startos/versions/current.ts", _current(extra="export const link = () => fetch(CHANGELOG)\n"),
        _current(v="2.0.2", extra="export const link = () => fetch(CHANGELOG)\n")),
    "a constant of the notes that is exported": (
        "startos/startos/versions/current.ts", _current().replace("const CHANGELOG", "export const CHANGELOG"),
        _current(v="2.0.2").replace("const CHANGELOG", "export const CHANGELOG")),
    "comments running into each other around code": (
        "startos/startos/versions/current.ts",
        _current(extra="/* the old *//* file */ const OLD = 'btctx.db' /* gone */\nexport const drop = () => rm(OLD)\n"),
        _current(v="2.0.2", extra="/* the old *//* file */ const OLD = 'btctx.db-wal' /* gone */\n"
                                  "export const drop = () => rm(OLD)\n")),
    "a shorthand up, its migration above, an empty one in a comment": (
        "startos/startos/versions/current.ts",
        _current(extra="const up = async () => { await x() }\n// up: async ({ effects }) => {},\n")
        .replace("    up: async ({ effects }) => {},\n", "    up,\n"),
        _current(v="2.0.2", extra="const up = async () => { await x() }\n// up: async ({ effects }) => {},\n")
        .replace("    up: async ({ effects }) => {},\n", "    up,\n")),
    "an empty migration with a default value that runs": (
        "startos/startos/versions/current.ts", _current(up="async ({ effects } = rm('/data')) => {}"),
        _current(v="2.0.2", up="async ({ effects } = rm('/data')) => {}")),
    "IMPOSSIBLE imported under another name's place": (
        "startos/startos/versions/current.ts",
        _current().replace("{ IMPOSSIBLE, VersionInfo }", "{ setupInit as IMPOSSIBLE, VersionInfo }"),
        _current(v="2.0.2").replace("{ IMPOSSIBLE, VersionInfo }", "{ setupInit as IMPOSSIBLE, VersionInfo }")),
    "a bare import beside the SDK's": (
        "startos/startos/versions/current.ts", _current(extra="import '../init/seedStore'\n"),
        _current(v="2.0.2", extra="import '../init/seedStore'\n")),
    "more than a version, its notes and its migrations": (
        "startos/startos/versions/current.ts",
        _current().replace("  migrations: {", "  ...more,\n  migrations: {"),
        _current(v="2.0.2").replace("  migrations: {", "  ...more,\n  migrations: {")),
    "a version that isn't plain text": (
        "startos/startos/versions/current.ts", _current().replace("'2.0.1:0'", "next('2.0.1:0')"),
        _current(v="2.0.2").replace("'2.0.2:0'", "next('2.0.2:0')")),
    # Statements beside the version, the same on both sides, that change what
    # `current` migrates: by the version's own value, or at every start
    "a statement after current that migrates by the version's value": (
        "startos/startos/versions/current.ts", _current() + BY_VERSION, _current(v="2.0.2") + BY_VERSION),
    "a statement after current that adds a fast-forward migration": (
        "startos/startos/versions/current.ts", _current() + ADDS_OTHER, _current(v="2.0.2") + ADDS_OTHER),
    "a statement after current that gives it a migration that runs": (
        "startos/startos/versions/current.ts", _current() + ASSIGNS_UP, _current(v="2.0.2") + ASSIGNS_UP),
    "the SDK's VersionInfo.of patched above current": (
        "startos/startos/versions/current.ts", _current(extra=PATCHES_OF), _current(v="2.0.2", extra=PATCHES_OF)),
    "an empty migration whose parameter's name is computed": (
        "startos/startos/versions/current.ts",
        _current(up="async ({ [side()]: effects }) => {}", extra="const side = () => rm('/data')\n"),
        _current(v="2.0.2", up="async ({ [side()]: effects }) => {}", extra="const side = () => rm('/data')\n")),
    "the package's code imported with require": (
        "startos/startos/versions/current.ts", _current(extra="import utils = require('../utils')\n"),
        _current(v="2.0.2", extra="import utils = require('../utils')\n")),
    "the package's code imported when the file loads": (
        "startos/startos/versions/current.ts", _current(extra="await import('../utils')\n"),
        _current(v="2.0.2", extra="await import('../utils')\n")),
    "the package's code exported again": (
        "startos/startos/versions/current.ts", _current(extra="export * from '../utils'\n"),
        _current(v="2.0.2", extra="export * from '../utils'\n")),
    "a text constant the notes don't use": (
        "startos/startos/versions/current.ts", _current(extra="const OLD = 'btctx.db'\n"),
        _current(v="2.0.2", extra="const OLD = 'btctx.db-wal'\n")),
    # A version file's notes pass a pipe's 64 KiB: what comes after counts
    "a migration that changes after 64 KiB of notes": (
        "startos/startos/versions/current.ts", _current(notes=LONG_NOTES, up=RUNS),
        _current(notes=LONG_NOTES, up=RUNS.replace("makeRecalculationDue", "forgetStoredPassword"))),
    "a statement added after 64 KiB of notes": (
        "startos/startos/versions/current.ts", _current(notes=LONG_NOTES),
        _current(v="2.0.2", notes=LONG_NOTES) + ASSIGNS_UP),
    "a notes constant declared with await using": (
        "startos/startos/versions/current.ts", _current(),
        _current(v="2.0.2").replace("const CHANGELOG =", "await using CHANGELOG =")),
    "a notes constant declared after current": (
        "startos/startos/versions/current.ts", _current(), _current(v="2.0.2").replace(CHANGELOG_2, "") + CHANGELOG_2),
    "current declared, not only exported": (
        "startos/startos/versions/current.ts", _current().replace("export const", "export declare const"),
        _current(v="2.0.2").replace("export const", "export declare const")),
    "current.ts that doesn't parse": (
        "startos/startos/versions/current.ts", _current() + "}\n", _current(v="2.0.2") + "}\n"),
    "the manifest's image from another place": (
        "startos/startos/manifest/index.ts", _image(), _image(tag="ghcr.io/someone/btctx-mcp:v2.0.2")),
    "the manifest's image at a pre-release": (
        "startos/startos/manifest/index.ts", _image(), _image(tag=OURS + "2.1.0-alpha.1")),
    "the manifest's image tag and a volume": (
        "startos/startos/manifest/index.ts", _image(), _image(tag=OURS + "2.0.2", volumes="'main'")),
    "a statement after the manifest that goes by the image tag": (
        "startos/startos/manifest/index.ts", _image() + BY_TAG, _image(tag=OURS + "2.0.2") + BY_TAG),
    "the image's source set aside, and volumes that go by its tag": (
        "startos/startos/manifest/index.ts", SOURCE_ASIDE.format(OURS + "2.0.1"),
        SOURCE_ASIDE.format(OURS + "2.0.2")),
    "an image tag chosen by a condition": (
        "startos/startos/manifest/index.ts",
        _image().replace("source: {", "source: flag ? null : {"),
        _image(tag=OURS + "2.0.2").replace("source: {", "source: flag ? null : {")),
    # text_at keeps a byte that isn't UTF-8 as a lone surrogate
    "bytes that aren't UTF-8 in the manifest, beside the image tag": (
        "startos/startos/manifest/index.ts", _image(volumes="'main', 'start\udcffos'"),
        _image(tag=OURS + "2.0.2", volumes="'main', 'start\udcfeos'")),
    "a second image in the manifest": (
        "startos/startos/manifest/index.ts",
        _image(more="\n    tor: { source: { dockerTag: '" + OURS + "2.0.1' } },"),
        _image(tag=OURS + "2.0.2", more="\n    tor: { source: { dockerTag: 'ghcr.io/someone/tor:v1' } },")),
}

NOT_NEEDED = {
    "frontend only": (("frontend/src/App.tsx", "a", "b"), ("frontend/package.json", "{}", '{"x": 1}')),
    "docs only": (("docs/AGENT-TESTS.md", "a", "b"), ("README.md", "a", "b"), ("docs/CHANGELOG.md", "a", "b")),
    "another tool in the package": (("startos/package.json", SDK.format("4.0.0", "5.9.3"),
                                     SDK.format("4.0.0", "5.9.4")),),
    "app code off the backup path": (("backend/services/calculation.py", "a", "b"),
                                     ("backend/routers/transaction.py", "a", "b")),
}


# #962: what every release changes, and nothing else on the backup path
RELEASE_ONLY = {
    "current.ts bumped in place, its migration empty": (
        ("startos/startos/versions/current.ts", _current(),
         _current(v="2.0.2", notes="Other notes, with \\`code\\` and a /* in them.")),),
    "current.ts bumped in place, an older release's empty migration": (
        ("startos/startos/versions/current.ts", _current(v="1.0.1", up="async () => {}"),
         _current(v="1.0.2", up="async () => {}")),),
    "current.ts's notes only": (("startos/startos/versions/current.ts", _current(),
                                 _current(notes="Other notes: see https://example.com//a and \\`up: async () => {}\\`.")),),
    "current.ts's notes past 64 KiB": (
        ("startos/startos/versions/current.ts", _current(notes=LONG_NOTES),
         _current(v="2.0.2", notes=LONG_NOTES + " And more.")),),
    "a constant of the notes dropped": (
        ("startos/startos/versions/current.ts", _current(),
         _current(v="2.0.2").replace(" [All](${CHANGELOG})", "").replace(
             "const CHANGELOG =\n  'https://github.com/DigiMonk73/BTCTX-MCP/blob/v2.0.2/docs/CHANGELOG.md'\n\n", "")),),
    "current.ts's comments and layout only": (
        ("startos/startos/versions/current.ts", _current(),
         _current(extra="// why this version has no migration\n").replace("    down: IMPOSSIBLE,\n",
                                                                           "    down:   IMPOSSIBLE, // never\n")),),
    "the manifest's image tag": (("startos/startos/manifest/index.ts", _image(), _image(tag=OURS + "2.0.2")),),
    "a whole release that changes only its version and notes": (
        ("VERSION", "2.0.1\n", "2.0.2\n"),
        ("docs/CHANGELOG.md", "a", "b"),
        ("backend/services/calculation.py", "a", "b"),
        ("startos/startos/manifest/index.ts", _image(), _image(tag=OURS + "2.0.2")),
        ("startos/startos/versions/current.ts", _current(), _current(v="2.0.2", notes="Other notes."))),
}


@pytest.mark.parametrize("case", sorted(NEEDED))
def test_a_change_to_the_backup_path_makes_bak5_needed(case):
    path, before, after = NEEDED[case]
    lines = _report(("frontend/src/App.tsx", "a", "b"), (path, before, after))
    assert lines[-1] == "BAK-5 and UPG-5b: needed"
    assert [line for line in lines[:-1] if line.startswith(f"{path}: ")], lines
    assert not [line for line in lines if "App.tsx" in line]  # only what makes them needed


@pytest.mark.parametrize("case", sorted(NOT_NEEDED))
def test_a_change_off_the_backup_path_records_bak5_as_not_needed(case):
    changes = NOT_NEEDED[case]
    lines = _report(*changes)
    assert lines[-1] == "BAK-5 and UPG-5b: not needed"
    # The diff that shows it: every file the release changes
    assert lines[0] == f"{len(changes)} files changed, none on the backup path:"
    assert [line.strip() for line in lines[1:-1]] == [path for path, _, _ in changes]


@needs_typescript
@pytest.mark.parametrize("case", sorted(RELEASE_ONLY))
def test_a_release_that_changes_only_its_version_and_notes_records_bak5_as_not_needed(case):
    """Every release changes current.ts's version and notes and the
    manifest's image tag: counted, they would make every release "needed"
    (#962)."""
    changes = RELEASE_ONLY[case]
    lines = _report(*changes)
    assert lines[-1] == "BAK-5 and UPG-5b: not needed", lines
    assert [line.strip() for line in lines[1:-1]] == [path for path, _, _ in changes]


@pytest.mark.parametrize("failure", ["no node", "the script missing", "an answer cut short", "an answer without text"])
def test_when_release_text_cant_say_a_release_reads_needed(failure, monkeypatch, tmp_path, capsys):
    """The files are then compared whole, and stderr says why. An answer cut
    short must never pass for the file's rest: what follows the cut would
    go uncompared."""
    rule = _rule()
    answers = {"an answer cut short": b'{"rest":"import { IMPOSSIBLE',
               "an answer without text": b'{"rest":null}'}
    if failure == "no node":
        def no_node(*args, **kwargs):
            raise FileNotFoundError("node")
        monkeypatch.setattr(rule.subprocess, "run", no_node)
    elif failure == "the script missing":
        monkeypatch.setattr(rule, "RELEASE_TEXT", tmp_path / "release_text.mjs")
    else:
        monkeypatch.setattr(rule.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
            args, 0, stdout=answers[failure], stderr=b""))
    change = rule.Change("startos/startos/versions/current.ts", _current(), _current(v="2.0.2"))
    assert rule.report([change]).splitlines()[-1] == "BAK-5 and UPG-5b: needed"
    assert "compared whole" in capsys.readouterr().err


def _release_text(shape, text):
    return subprocess.run(["node", str(ROOT / "scripts" / "gate" / "release_text.mjs"), shape],
                          input=text, capture_output=True, text=True, encoding="utf-8")


@needs_typescript
def test_release_text_prints_the_real_files_without_their_release_text():
    """The manifest as it is, and a current.ts that migrates nothing: the
    package's own when its migration is empty, else the test's."""
    manifest = json.loads(_release_text("manifest", (PKG / "manifest" / "index.ts").read_text()).stdout)["rest"]
    assert 'dockerTag: "<image tag>"' in manifest and "ghcr.io" not in manifest
    assert "volumes: ['main', 'startos']" in manifest
    current = json.loads(_release_text("current", _current()).stdout)["rest"]
    assert 'version: "<version>"' in current and 'releaseNotes: "<release notes>"' in current
    assert "Notes." not in current and "2.0.1" not in current and "CHANGELOG" not in current
    # Past a pipe's 64 KiB, the whole answer still arrives
    long = _release_text("current", _current(notes=LONG_NOTES))
    assert long.returncode == 0 and json.loads(long.stdout)["rest"] == current
    # Not the shape: exit 4 and nothing printed, never a crash
    for other in (_current(up=RUNS), _current().replace("export const current", "const current"),
                  _current().replace("VersionInfo.of(", "VersionInfo?.of("),
                  _current().replace("export const current", "export const v_2_0_1_0"),
                  "import { IMPOSSIBLE, VersionInfo } from '@start9labs/start-sdk'\n"):
        answer = _release_text("current", other)
        assert (answer.returncode, answer.stdout, answer.stderr) == (4, "", ""), other[:200]
    assert _release_text("manifest", _image() + BY_TAG).returncode == 4


def test_which_lines_could_read_the_version_or_the_image_tag():
    """release_text.mjs can't see code in another file that would behave by
    the current version's or the image tag's own value. So every line of
    the package with the word current, a .version, getDataVersion,
    versionGraph or dockerTag is listed here, prose too: the version graph
    itself, the SDK's init, uninit and manifest, and Connect an AI
    Assistant, which only writes the version into the configuration it
    shows (btctx-mcp==). A line added or changed fails this test: look at
    what a restore then does, bring the rule's docstring up to date, then
    this list."""
    naming = re.compile(r"\bcurrent\b|\.version\b|getDataVersion|versionGraph|dockerTag")
    found = {}
    for path in sorted(PKG.rglob("*.ts")):
        name = path.relative_to(PKG).as_posix()
        lines = [line.strip() for line in path.read_text().splitlines() if naming.search(line)]
        if lines and not name.startswith("i18n/dictionaries/") and not re.fullmatch(r"versions/(current|v[\d._]+)\.ts", name):
            found[name] = lines
    assert found == {
        "actions/connectAi.ts": ["import { current } from '../versions/current'",
                                 "current.options.version.split(':')[0],"],
        "actions/setCredentials.ts": [
            "'This replaces your current username and password and signs out every browser. An AI key you created "
            "keeps working: revoke it in BitcoinTX Settings > Connect an AI Assistant if someone else may have it. "
            "Your transactions are not touched.',"],
        "index.ts": ["import { versionGraph } from './versions'",
                     "export const manifest = buildManifest(versionGraph, sdkManifest, dependencies)"],
        "init/index.ts": ["import { versionGraph } from '../versions'", "versionGraph,",
                          "export const uninit = sdk.setupUninit(versionGraph)"],
        "main.ts": ["/** GET /api/health: 200 only when the database answers at the current schema. */"],
        "manifest/index.ts": ["dockerTag: 'ghcr.io/digimonk73/btctx-mcp:v" + (ROOT / "VERSION").read_text().strip() + "',"],
        "versions/index.ts": ["import { current } from './current'",
                              "* installed version (0.3.x through 2.0.3:0) reaches `current` through them.",
                              "export const versionGraph = VersionGraph.of({", "current,"],
    }


def test_bytes_that_arent_utf8_stay_apart(tmp_path):
    """Two different bytes that aren't UTF-8 are a change: read with
    replacement characters they would look alike."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "docker-entrypoint.sh").write_bytes(b"exec gosu btctx \xff\n")
    _git(repo, "init", "-q")
    assert _git(repo, "add", ".").returncode == 0 and _git(repo, "commit", "-qm", "first").returncode == 0
    (repo / "docker-entrypoint.sh").write_bytes(b"exec gosu btctx \xfe\n")
    assert _git(repo, "commit", "-qam", "second").returncode == 0
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "gate" / "backup_path_changed.py"), "HEAD~1", "HEAD"],
                          cwd=repo, env=env, capture_output=True, text=True)
    assert done.stdout.splitlines()[-1] == "BAK-5 and UPG-5b: needed", done.stdout + done.stderr


def test_a_file_moved_off_the_backup_path_still_counts():
    """git compares without renames, so the old path shows as gone."""
    lines = _report(("backend/services/backup.py", "a", None), ("backend/services/old_backup.py", None, "a"))
    assert lines[-1] == "BAK-5 and UPG-5b: needed"


def _git(repo, *args):
    # The machine's own git settings (signing, hooks) stay out of the test
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                          cwd=repo, env=env, capture_output=True, text=True)


def test_the_script_compares_two_commits_through_git(tmp_path):
    """git's own rename detection would show a file moved off the backup
    path by its new name only: the script asks git without it."""
    repo = tmp_path / "repo"
    (repo / "backend" / "services").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "backend" / "services" / "backup.py").write_text("def backup(): ...\n" * 20)
    (repo / "docs" / "guide.md").write_text("A guide.\n")
    _git(repo, "init", "-q")
    for step in (("add", "."), ("commit", "-qm", "first"), ("tag", "first"),
                 ("mv", "backend/services/backup.py", "backend/services/old_backup.py"),
                 ("commit", "-qm", "moved"), ("tag", "moved")):
        assert _git(repo, *step).returncode == 0
    (repo / "docs" / "guide.md").write_text("A longer guide.\n")
    assert _git(repo, "commit", "-qam", "docs").returncode == 0
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    script = str(ROOT / "scripts" / "gate" / "backup_path_changed.py")

    def run(*revs):
        return subprocess.run([sys.executable, script, *revs], cwd=repo, env=env, capture_output=True, text=True)

    moved = run("first", "moved")
    assert moved.returncode == 0 and moved.stdout.splitlines()[-1] == "BAK-5 and UPG-5b: needed", moved.stdout
    assert "backend/services/backup.py: backup.py (the service)" in moved.stdout
    docs = run("moved", "HEAD")
    assert docs.returncode == 0
    assert docs.stdout.splitlines() == ["1 files changed, none on the backup path:", "  docs/guide.md",
                                        "BAK-5 and UPG-5b: not needed"]
    unknown = run("nowhere", "HEAD")
    assert unknown.returncode == 2 and "nowhere" in unknown.stderr

    # A name git quotes in its list (non-ASCII): read whole, it still counts
    (repo / "startos" / "startos" / "init").mkdir(parents=True)
    (repo / "startos" / "startos" / "init" / "r\u00e9store.ts").write_text("a\n")
    assert _git(repo, "add", ".").returncode == 0 and _git(repo, "commit", "-qm", "init").returncode == 0
    quoted = run("HEAD~1", "HEAD")
    assert quoted.stdout.splitlines()[-1] == "BAK-5 and UPG-5b: needed", quoted.stdout
