#!/usr/bin/env node
// What a release always changes in the StartOS package, left out of a file
// so that scripts/gate/backup_path_changed.py can compare the rest (#962):
//
//   node scripts/gate/release_text.mjs current  < startos/startos/versions/current.ts
//   node scripts/gate/release_text.mjs manifest < startos/startos/manifest/index.ts
//
// Exit 0: prints {"rest": "<the file without its release text>"}, as JSON so
// a print cut short can't pass for a whole one. The rest has no comments and
// TypeScript's own layout, so two are equal exactly when nothing else
// differs. Exit 4: the file isn't the expected shape, and the caller
// compares it whole. Exit 3: no TypeScript (`npm ci` in startos/).
//
// The file is read with TypeScript's own parser (startos/node_modules),
// never with text patterns, which misread a string, a comment or a template
// in each of four reviews (#957).
//
// current: a version bumped in place. Left out: the version, the release
// notes, and each constant only the notes use (the CHANGELOG's link). Only
// when nothing in the file can make the new version behave differently on a
// restore, so the file must hold exactly:
//   - imports that are named and from the SDK, VersionInfo and IMPOSSIBLE
//     under their own names (a file importing the package's code could run it);
//   - text constants the notes use, and only the notes;
//   - `export const current = VersionInfo.of({ version, releaseNotes, migrations })`,
//     where migrations is exactly an `up` that is an arrow function taking
//     nothing or `{ effects }`, with an empty body, and `down: IMPOSSIBLE`.
//     A migration that runs would run again under the new version; `other`
//     adds paths to the version graph (#957's last review).
// Any other statement (one that changes `current` after it is made, patches
// the SDK, or imports another way) makes the file compared whole.
// manifest: the image's tag, `ghcr.io/digimonk73/btctx-mcp:v<X.Y.Z>`, when
// the file has exactly one dockerTag. What the image holds on the backup
// path has rules of its own (the Dockerfile, the entrypoint, the app's files).
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const SDK = '@start9labs/start-sdk'
const IMAGE = /^ghcr\.io\/digimonk73\/btctx-mcp:v\d+\.\d+\.\d+$/
const NO_TYPESCRIPT = 3
const NOT_THE_SHAPE = 4

function loadTypeScript() {
  try {
    return createRequire(path.join(ROOT, 'startos', 'package.json'))('typescript')
  } catch {
    console.error("release_text.mjs needs TypeScript: run `npm ci` in startos/")
    process.exit(NO_TYPESCRIPT)
  }
}

const ts = loadTypeScript()

function parse(text) {
  const file = ts.createSourceFile('file.ts', text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  return file.parseDiagnostics.length ? null : file
}

const isText = (node) => ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)
const isConst = (statement) => (statement.declarationList.flags & ts.NodeFlags.Const) !== 0
const isExported = (statement) => (statement.modifiers ?? []).some((m) => m.kind === ts.SyntaxKind.ExportKeyword)
const within = (node, outer) => node.pos >= outer.pos && node.end <= outer.end

function everyNode(root, visit) {
  visit(root)
  ts.forEachChild(root, (child) => everyNode(child, visit))
}

/** An object literal's properties by name, or null unless each is a plain
 * `name: value`, named once. */
function plainProperties(object) {
  const found = new Map()
  for (const property of object.properties) {
    if (!ts.isPropertyAssignment(property)) return null
    if (!ts.isIdentifier(property.name) && !ts.isStringLiteral(property.name)) return null
    if (found.has(property.name.text)) return null
    found.set(property.name.text, property.initializer)
  }
  return found
}

function hasExactly(properties, names) {
  return properties !== null && properties.size === names.length && names.every((name) => properties.has(name))
}

/** Whether `statement` is `import { A, B } from '<the SDK>'`, nothing renamed. */
function isSdkImport(statement) {
  const clause = statement.importClause
  if (statement.moduleSpecifier.text !== SDK || !clause || clause.name || clause.isTypeOnly) return false
  if (!clause.namedBindings || !ts.isNamedImports(clause.namedBindings)) return false
  return clause.namedBindings.elements.every((element) => !element.propertyName)
}

/** Whether the file's imports are the SDK's alone, VersionInfo and
 * IMPOSSIBLE among them. */
function importsOnlyTheSdk(file) {
  const imports = file.statements.filter(ts.isImportDeclaration)
  if (!imports.every(isSdkImport)) return false
  const names = imports.flatMap((statement) => statement.importClause.namedBindings.elements.map((e) => e.name.text))
  return names.includes('VersionInfo') && names.includes('IMPOSSIBLE')
}

/** The file's `export const current = VersionInfo.of({...})` as [statement,
 * object], or null unless it has exactly one. */
function versionInfo(file) {
  const found = []
  for (const statement of file.statements) {
    if (!ts.isVariableStatement(statement)) continue
    for (const declaration of statement.declarationList.declarations) {
      if (!ts.isIdentifier(declaration.name) || declaration.name.text !== 'current') continue
      const call = declaration.initializer
      const ok = isExported(statement) && isConst(statement) && statement.declarationList.declarations.length === 1
        && !declaration.type && call && ts.isCallExpression(call) && !call.typeArguments
        && ts.isPropertyAccessExpression(call.expression) && !call.expression.questionDotToken
        && ts.isIdentifier(call.expression.expression) && call.expression.expression.text === 'VersionInfo'
        && call.expression.name.text === 'of' && call.arguments.length === 1
        && ts.isObjectLiteralExpression(call.arguments[0])
      found.push(ok ? [statement, call.arguments[0]] : null)
    }
  }
  return found.length === 1 ? found[0] : null
}

/** Whether `parameters` is `()` or `({ effects })`: no default value, no
 * computed name, nothing that could run when the migration is called. */
function takesNothingOrEffects(parameters) {
  if (parameters.length === 0) return true
  const [only] = parameters
  if (parameters.length !== 1 || only.initializer || only.dotDotDotToken || only.type) return false
  if (!ts.isObjectBindingPattern(only.name) || only.name.elements.length !== 1) return false
  const [element] = only.name.elements
  return !element.propertyName && !element.dotDotDotToken && !element.initializer
    && ts.isIdentifier(element.name) && element.name.text === 'effects'
}

/** Whether `migrations` can do nothing: `{ up: <arrow taking nothing or
 * { effects }, empty body>, down: IMPOSSIBLE }`. */
function migratesNothing(migrations) {
  if (!ts.isObjectLiteralExpression(migrations)) return false
  const properties = plainProperties(migrations)
  if (!hasExactly(properties, ['up', 'down'])) return false
  const up = properties.get('up')
  const down = properties.get('down')
  if (!ts.isArrowFunction(up) || up.typeParameters || up.type || !takesNothingOrEffects(up.parameters)) return false
  if (!ts.isBlock(up.body) || up.body.statements.length !== 0) return false
  return ts.isIdentifier(down) && down.text === 'IMPOSSIBLE'
}

/** The file's own text constants, by name: each a statement
 * `const NAME = '<text>'` at the top, alone and not exported. */
function textConstants(file) {
  const found = new Map()
  for (const statement of file.statements) {
    if (!ts.isVariableStatement(statement) || !isConst(statement) || statement.modifiers?.length) continue
    const [declaration, ...more] = statement.declarationList.declarations
    if (more.length === 0 && ts.isIdentifier(declaration.name) && !declaration.type
        && declaration.initializer && isText(declaration.initializer)) {
      found.set(declaration.name.text, statement)
    }
  }
  return found
}

/** The constants the notes name, or null when the notes hold anything but
 * text: a string, or a template whose every `${...}` is one of `constants`;
 * alone or one per language. */
function notesConstants(notes, constants) {
  const used = new Set()
  const isNote = (node) => {
    if (isText(node)) return true
    if (!ts.isTemplateExpression(node)) return false
    return node.templateSpans.every((span) => {
      const named = ts.isIdentifier(span.expression) && constants.has(span.expression.text)
      if (named) used.add(span.expression.text)
      return named
    })
  }
  if (ts.isObjectLiteralExpression(notes)) {
    const properties = plainProperties(notes)
    return properties !== null && [...properties.values()].every(isNote) ? used : null
  }
  return isNote(notes) ? used : null
}

/** Whether `name` is used only inside `notes`, besides where it is declared. */
function usedOnlyIn(file, name, declared, notes) {
  let elsewhere = false
  everyNode(file, (node) => {
    if (ts.isIdentifier(node) && node.text === name && !within(node, declared) && !within(node, notes)) {
      elsewhere = true
    }
  })
  return !elsewhere
}

/** current.ts's release text, as [node, what replaces it] pairs: null unless
 * the file is a version bumped in place that migrates nothing, and holds
 * nothing else. */
function currentHoles(file) {
  if (!importsOnlyTheSdk(file)) return null
  const [statement, info] = versionInfo(file) ?? []
  const properties = info && plainProperties(info)
  if (!hasExactly(properties, ['version', 'releaseNotes', 'migrations'])) return null
  const version = properties.get('version')
  const notes = properties.get('releaseNotes')
  if (!isText(version) || !migratesNothing(properties.get('migrations'))) return null
  const constants = textConstants(file)
  const used = notesConstants(notes, constants)
  if (used === null) return null
  const holes = [[version, '"<version>"'], [notes, '"<release notes>"']]
  const allowed = new Set([statement, ...file.statements.filter(ts.isImportDeclaration)])
  for (const name of used) {
    const declared = constants.get(name)
    if (!usedOnlyIn(file, name, declared, notes)) return null
    holes.push([declared, ''])
    allowed.add(declared)
  }
  // Nothing else may stand in the file: a statement after `current` could
  // change its migrations, by the version's own value too
  return file.statements.every((each) => allowed.has(each)) ? holes : null
}

/** The manifest's image tag, when it is the file's only dockerTag and names
 * BitcoinTX's image at a released version. */
function manifestHoles(file) {
  const tags = []
  everyNode(file, (node) => {
    const named = (ts.isPropertyAssignment(node) || ts.isShorthandPropertyAssignment(node)
      || ts.isMethodDeclaration(node) || ts.isGetAccessorDeclaration(node))
      && node.name && (ts.isIdentifier(node.name) || ts.isStringLiteral(node.name)) && node.name.text === 'dockerTag'
    if (named) tags.push(node)
  })
  if (tags.length !== 1 || !ts.isPropertyAssignment(tags[0])) return null
  const tag = tags[0].initializer
  return isText(tag) && IMAGE.test(tag.text) ? [[tag, '"<image tag>"']] : null
}

const HOLES = { current: currentHoles, manifest: manifestHoles }

/** `text` without its release text, or null when it isn't the expected
 * shape. */
export function withoutReleaseText(shape, text) {
  const file = parse(text)
  const holes = file && HOLES[shape](file)
  if (!holes) return null
  let out = text
  for (const [node, replacement] of holes.sort((a, b) => b[0].getStart(file) - a[0].getStart(file))) {
    out = out.slice(0, node.getStart(file)) + replacement + out.slice(node.getEnd())
  }
  const rest = parse(out)
  return rest && ts.createPrinter({ removeComments: true }).printFile(rest)
}

function main() {
  const shape = process.argv[2]
  if (!Object.hasOwn(HOLES, shape) || process.argv.length !== 3) {
    console.error('usage: release_text.mjs current|manifest < file')
    return 2
  }
  const rest = withoutReleaseText(shape, readFileSync(0, 'utf8'))
  if (rest === null) return NOT_THE_SHAPE
  process.stdout.write(JSON.stringify({ rest }))
  return 0
}

// exitCode, never exit(): exit() drops what a pipe hasn't taken yet, and a
// version file's notes pass a pipe's 64 KiB
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = main()
