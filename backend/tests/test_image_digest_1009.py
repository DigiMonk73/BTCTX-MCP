"""
scripts/image_digest.py: the released image's digest, written beside its
tag in the copy of the StartOS package that goes to the mirror (#1009).
Start9 builds its package from the mirror later, fetching the image the
manifest names: with the digest, it gets the image our release published or
its build fails. A stand-in for the registry, no network.
"""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "ghcr.io/digimonk73/btctx-mcp:v2.0.3"
OCI_INDEX = "application/vnd.oci.image.index.v1+json"
CHALLENGE = 'Bearer realm="https://ghcr.io/token",service="ghcr.io",scope="repository:digimonk73/btctx-mcp:pull"'
MANIFEST = ("export const manifest = setupManifest({{\n  images: {{\n    main: {{\n      source: {{\n"
            "        // published by image.yml\n        dockerTag:{}'{}',\n      }},\n"
            "      arch: ['x86_64', 'aarch64'],\n    }},\n  }},\n}})\n")
ONE_LINE, OWN_LINE = " ", "\n          "  # the tag beside dockerTag, or under it as the formatter puts a long one


def _script():
    spec = importlib.util.spec_from_file_location("image_digest", ROOT / "scripts" / "image_digest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def index(*platforms, extra=()):
    entries = [{"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": "sha256:" + "ab" * 32,
                "platform": {"os": system, "architecture": architecture}} for system, architecture in platforms]
    return json.dumps({"schemaVersion": 2, "mediaType": OCI_INDEX, "manifests": [*entries, *extra]}).encode()


BOTH = index(("linux", "amd64"), ("linux", "arm64"),
             extra=[{"digest": "sha256:" + "cd" * 32, "platform": {"os": "unknown", "architecture": "unknown"}}])
DIGEST = "sha256:" + hashlib.sha256(BOTH).hexdigest()


def registry(body=BOTH, content_type=OCI_INDEX, header="its own", status=200, signs_in=True, asked=None):
    """A registry's answers: a 401 naming where the pull token is, the
    token, then the manifest list."""
    said = "sha256:" + hashlib.sha256(body).hexdigest() if header == "its own" else header

    def get(url, headers):
        if asked is not None:
            asked.append((url, headers))
        if url.startswith("https://ghcr.io/token"):
            return 200, {}, b'{"token": "pull-token"}'
        if signs_in and "Authorization" not in headers:
            return 401, {"www-authenticate": CHALLENGE}, b""
        answered = {"content-type": content_type}
        if said is not None:
            answered["docker-content-digest"] = said
        return status, answered, body
    return get


def test_the_digest_is_the_manifest_lists_own_bytes():
    asked = []
    assert _script().index_digest(IMAGE, registry(asked=asked)) == DIGEST
    urls = [url for url, _ in asked]
    assert urls == ["https://ghcr.io/v2/digimonk73/btctx-mcp/manifests/v2.0.3",
                    "https://ghcr.io/token?service=ghcr.io&scope=repository:digimonk73/btctx-mcp:pull",
                    "https://ghcr.io/v2/digimonk73/btctx-mcp/manifests/v2.0.3"]
    # Only a manifest list is asked for, never one architecture's manifest
    assert asked[0][1]["Accept"] == f"{OCI_INDEX}, application/vnd.docker.distribution.manifest.list.v2+json"
    assert asked[2][1]["Authorization"] == "Bearer pull-token"
    # A registry that sends no digest header: the bytes decide alone
    assert _script().index_digest(IMAGE, registry(header=None, signs_in=False)) == DIGEST


@pytest.mark.parametrize("answer, why", [
    (dict(status=404), "is the image published yet?"),
    (dict(status=500), "the registry answered 500"),
    (dict(content_type="application/vnd.oci.image.manifest.v1+json"), "isn't a manifest list"),
    (dict(header="sha256:" + "00" * 32), "its bytes are"),
    (dict(body=index(("linux", "amd64"))), "lacks linux/arm64"),
    (dict(body=index(("linux", "arm64"), ("windows", "amd64"))), "lacks linux/amd64"),
    (dict(body=b"{}", header=None), "can't be read"),
    (dict(body=b"not json", header=None), "can't be read"),
])
def test_a_list_that_isnt_what_start9_needs_gives_no_digest(answer, why):
    script = _script()
    with pytest.raises(script.Refused, match=why):
        script.index_digest(IMAGE, registry(**answer))


@pytest.mark.parametrize("image", [
    "ghcr.io/someone/btctx-mcp:v2.0.3", "docker.io/digimonk73/btctx-mcp:v2.0.3", "ghcr.io/digimonk73/btctx-mcp:latest",
    "ghcr.io/digimonk73/btctx-mcp:v2.1.0-alpha.1", "ghcr.io/digimonk73/btctx-mcp:v2.0.3@sha256:" + "ab" * 32,
    "ghcr.io/digimonk73/btctx-mcp:v2.0.3/../other", "",
])
def test_only_bitcointxs_image_at_a_released_version_is_looked_up(image):
    script = _script()

    def never(url, headers):
        raise AssertionError(f"asked {url}")

    with pytest.raises(script.Refused, match="released version"):
        script.index_digest(image, never)


def test_write_puts_the_digest_on_the_one_tag_line(tmp_path):
    script = _script()
    manifest = tmp_path / "index.ts"
    manifest.write_text(MANIFEST.format(ONE_LINE, IMAGE))
    line = f"dockerTag: '{IMAGE}@{DIGEST}',"
    assert script.write_digest(manifest, registry()) == line
    assert manifest.read_text() == MANIFEST.format(OWN_LINE, f"{IMAGE}@{DIGEST}")
    # Again on what it wrote: the same tag, the file as it is
    assert script.write_digest(manifest, registry()) == line
    assert manifest.read_text() == MANIFEST.format(OWN_LINE, f"{IMAGE}@{DIGEST}")
    # And back: the manifest as startos/ has it, without asking the registry
    assert script.without_digest(manifest.read_text()) == MANIFEST.format(ONE_LINE, IMAGE)
    assert script.without_digest(MANIFEST.format(ONE_LINE, IMAGE)) == MANIFEST.format(ONE_LINE, IMAGE)
    assert script.without_digest("export const x = 1\n") == "export const x = 1\n"


@pytest.mark.parametrize("text, why", [
    (MANIFEST.format(ONE_LINE, IMAGE).replace("dockerTag", "dockerImage"), "exactly one dockerTag"),
    (MANIFEST.format(ONE_LINE, IMAGE) + MANIFEST.format(ONE_LINE, IMAGE), "exactly one dockerTag"),
    (MANIFEST.format(ONE_LINE, IMAGE) + "// dockerTag is above\n", "exactly one dockerTag"),
    (MANIFEST.format(ONE_LINE, IMAGE).replace(f"'{IMAGE}'", f'"{IMAGE}"'), "exactly one dockerTag"),
    (MANIFEST.format(ONE_LINE, IMAGE).replace(f"'{IMAGE}',", "tag(),"), "exactly one dockerTag"),
    (MANIFEST.format(ONE_LINE, "ghcr.io/someone/else:v1.0.0"), "released version"),
    (MANIFEST.format(OWN_LINE, f"{IMAGE}@sha256:" + "ef" * 32), "the registry's is"),
])
def test_write_leaves_a_file_it_doesnt_know_as_it_is(tmp_path, text, why):
    script = _script()
    manifest = tmp_path / "index.ts"
    manifest.write_text(text)
    with pytest.raises(script.Refused, match=why):
        script.write_digest(manifest, registry())
    assert manifest.read_text() == text


def test_a_registry_out_of_reach_stops_the_command_with_the_reason(tmp_path, monkeypatch):
    """Exit 1 and the file untouched: the mirror sync stops before it
    commits or pushes anything."""
    import subprocess
    import sys

    manifest = tmp_path / "index.ts"
    manifest.write_text(MANIFEST.format(ONE_LINE, IMAGE))
    monkeypatch.setenv("IMAGE_REGISTRY_URL", "http://127.0.0.1:9")  # the discard port: nothing answers
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "image_digest.py"), "--write", str(manifest)],
                          capture_output=True, text=True)
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.startswith("image_digest.py: can't reach 127.0.0.1:9")
    assert manifest.read_text() == MANIFEST.format(ONE_LINE, IMAGE)


def test_the_digest_line_is_as_the_packages_formatter_writes_it(tmp_path):
    """Start9's build formats the package before it packs: a line it would
    change makes their package differ from the mirror's commit."""
    import shutil
    import subprocess

    prettier = ROOT / "startos" / "node_modules" / ".bin" / "prettier"
    if shutil.which("node") is None or not prettier.exists():
        pytest.skip("needs node and startos/node_modules (npm ci in startos/)")
    written = tmp_path / "index.ts"
    shutil.copy(ROOT / "startos" / "startos" / "manifest" / "index.ts", written)
    _script().write_digest(written, registry())
    assert f"v{(ROOT / 'VERSION').read_text().strip()}@{DIGEST}" in written.read_text()
    checked = subprocess.run([str(prettier), "--config", ".prettierrc", "--check", str(written)],
                             cwd=ROOT / "startos", capture_output=True, text=True)
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_the_real_manifest_has_the_line_write_knows():
    """startos/ keeps the plain tag; the line is the one --write rewrites."""
    script = _script()
    text = (ROOT / "startos" / "startos" / "manifest" / "index.ts").read_text()
    found = script.TAG_LINE.findall(text)
    assert len(found) == 1 and text.count("dockerTag") == 1
    version = (ROOT / "VERSION").read_text().strip()
    assert script.TAG_LINE.search(text)["image"] == f"ghcr.io/digimonk73/btctx-mcp:v{version}"
    assert script.TAG_LINE.search(text)["digest"] is None
