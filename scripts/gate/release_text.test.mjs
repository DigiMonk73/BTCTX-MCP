// release_text.mjs with the TypeScript startos/ installs (#962). A
// TypeScript whose API the script can't use must fail a test, not turn
// every release's answer into "needed" unseen. The cases themselves are
// backend/tests/test_gate_backup_path_924.py's, which CI's StartOS job runs
// too.
//
//   node --test scripts/gate/release_text.test.mjs
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { withoutReleaseText } from './release_text.mjs'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')

const current = (version, notes, up = 'async ({ effects }) => {}') => `import { IMPOSSIBLE, VersionInfo } from '@start9labs/start-sdk'

const CHANGELOG =
  'https://github.com/DigiMonk73/BTCTX-MCP/blob/v${version}/docs/CHANGELOG.md'

/** ${version}:0, ${notes} */
export const current = VersionInfo.of({
  version: '${version}:0',
  releaseNotes: {
    en_US: \`${notes} [All](\${CHANGELOG})\`,
  },
  migrations: {
    up: ${up},
    down: IMPOSSIBLE,
  },
})
`

test('a version bumped in place that migrates nothing: only its release text is left out', () => {
  const before = withoutReleaseText('current', current('2.0.1', 'Notes.'))
  assert.equal(before, withoutReleaseText('current', current('2.0.2', 'Other notes, with a /* and a // in them.')))
  assert.match(before, /version: "<version>"/)
  assert.doesNotMatch(before, /CHANGELOG/)
  assert.match(before, /up: async \(\{ effects \}\) => \{ \}/)
})

test('a migration that runs: not the shape', () => {
  const runs = current('2.0.2', 'Notes.', 'async ({ effects }) => {\n      await makeRecalculationDue(effects)\n    }')
  assert.equal(withoutReleaseText('current', runs), null)
})

test('a fast-forward migration: not the shape', () => {
  const other = current('2.0.2', 'Notes.').replace(
    '    down: IMPOSSIBLE,\n',
    "    down: IMPOSSIBLE,\n    other: { '>=1.0.0:0': { up: async () => {} } },\n",
  )
  assert.equal(withoutReleaseText('current', other), null)
})

test('a statement after current: not the shape', () => {
  const after = current('2.0.2', 'Notes.') + 'current.options.migrations.up = async () => { await rm() }\n'
  assert.equal(withoutReleaseText('current', after), null)
})

test("the package's manifest: only the image's tag is left out", () => {
  const manifest = readFileSync(path.join(ROOT, 'startos', 'startos', 'manifest', 'index.ts'), 'utf8')
  const left = withoutReleaseText('manifest', manifest)
  assert.match(left, /dockerTag: "<image tag>"/)
  assert.doesNotMatch(left, /ghcr\.io/)
  assert.match(left, /volumes: \['main', 'startos'\]/)
  const elsewhere = manifest.replace('ghcr.io/digimonk73/', 'ghcr.io/someone/')
  assert.equal(withoutReleaseText('manifest', elsewhere), null)
})
