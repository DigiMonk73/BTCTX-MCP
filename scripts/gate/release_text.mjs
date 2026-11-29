#!/usr/bin/env node
// What a release always changes in the StartOS package, left out of a file
// so that scripts/gate/backup_path_changed.py can compare the rest (#962):
//
//   node scripts/gate/release_text.mjs current  < startos/startos/versions/current.ts
//   node scripts/gate/release_text.mjs manifest < startos/startos/manifest/index.ts
//
// Prints the file with its release text replaced by a placeholder, its
// comments gone and its layout TypeScript's own, so two prints are equal
// exactly when nothing else differs. A file that isn't the expected shape is
// printed as it came, and so is compared whole, as before #962.
//
// The file is read with TypeScript's own parser (startos/node_modules, so
// `npm ci` in startos/ first; exit 3 without it), never with text patterns:
// four reviews of those each found a string, a comment or a template they
// misread (#957).
//
// current: a version bumped in place. Left out: the version, the release
// notes, and each constant only the notes use (the CHANGELOG's link). Only
// when the rest can't make the new version behave differently on a restore:
//   - every import is named and from the SDK, VersionInfo and IMPOSSIBLE
//     under their own names (a file importing the package's code could run it);
//   - `export const current = VersionInfo.of({ version, releaseNotes, migrations })`,
//     with nothing else in it;
//   - migrations is exactly an `up` that is an arrow function with an empty
//     body and no default values, and `down: IMPOSSIBLE`. A migration that
//     runs would run again under the new version; `other` adds paths to the
//     version graph (#957's last review).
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

/** Whether every import is `import { A, B } from '<the SDK>'`, with
 * VersionInfo and IMPOSSIBLE among them, none renamed, and nothing in the
 * file declaring those two names again. */
function importsOnlyTheSdk(file) {
  const names = new Set()
  for (const statement of file.statements) {
    if (!ts.isImportDeclaration(statement)) continue
    const clause = statement.importClause
    if (statement.moduleSpecifier.text !== SDK || !clause || clause.name) return false
    if (!clause.namedBindings || !ts.isNamedImports(clause.namedBindings)) return false
    for (const element of clause.namedBindings.elements) {
      if (element.propertyName) return false
      names.add(element.name.text)
    }
  }
  if (!names.has('VersionInfo') || !names.has('IMPOSSIBLE')) return false
  let declaredAgain = false
  everyNode(file, (node) => {
    const name = node.name
    if (name && ts.isIdentifier(name) && ['VersionInfo', 'IMPOSSIBLE'].includes(name.text)
        && !ts.isImportSpecifier(node) && !ts.isPropertyAssignment(node) && !ts.isPropertyAccessExpression(node)) {
      declaredAgain = true
    }
  })
  return !declaredAgain
}

/** The object given to `export const current = VersionInfo.of({...})`, the
 * file's only one, or null. */
function versionInfo(file) {
  const found = []
  for (const statement of file.statements) {
    if (!ts.isVariableStatement(statement)) continue
    for (const declaration of statement.declarationList.declarations) {
      if (!ts.isIdentifier(declaration.name) || declaration.name.text !== 'current') continue
      const call = declaration.initializer
      const ok = isExported(statement) && isConst(statement) && statement.declarationList.declarations.length === 1
        && call && ts.isCallExpression(call) && ts.isPropertyAccessExpression(call.expression)
        && ts.isIdentifier(call.expression.expression) && call.expression.expression.text === 'VersionInfo'
        && call.expression.name.text === 'of' && call.arguments.length === 1
        && ts.isObjectLiteralExpression(call.arguments[0])
      found.push(ok ? call.arguments[0] : null)
    }
  }
  return found.length === 1 ? found[0] : null
}

/** Whether `migrations` can do nothing: `{ up: <arrow, empty body, no
 * default values>, down: IMPOSSIBLE }`. */
function migratesNothing(migrations) {
  if (!ts.isObjectLiteralExpression(migrations)) return false
  const properties = plainProperties(migrations)
  if (!hasExactly(properties, ['up', 'down'])) return false
  const up = properties.get('up')
  const down = properties.get('down')
  if (!ts.isArrowFunction(up) || !ts.isBlock(up.body) || up.body.statements.length !== 0) return false
  let defaults = false
  for (const parameter of up.parameters) everyNode(parameter, (node) => { if (node.initializer) defaults = true })
  return !defaults && ts.isIdentifier(down) && down.text === 'IMPOSSIBLE'
}

/** The file's own text constants: `const NAME = '<text>'` at the top, not
 * exported. */
function textConstants(file) {
  const found = new Map()
  for (const statement of file.statements) {
    if (!ts.isVariableStatement(statement) || !isConst(statement) || isExported(statement)) continue
    for (const declaration of statement.declarationList.declarations) {
      if (ts.isIdentifier(declaration.name) && declaration.initializer && isText(declaration.initializer)) {
        found.set(declaration.name.text, declaration)
      }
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
function usedOnlyIn(file, name, declaration, notes) {
  let elsewhere = false
  everyNode(file, (node) => {
    if (ts.isIdentifier(node) && node.text === name && node !== declaration.name && !within(node, notes)) {
      elsewhere = true
    }
  })
  return !elsewhere
}

/** current.ts's release text, as [node, placeholder] pairs: empty unless the
 * file is a version bumped in place that migrates nothing. */
function currentHoles(file) {
  if (!importsOnlyTheSdk(file)) return []
  const info = versionInfo(file)
  const properties = info && plainProperties(info)
  if (!hasExactly(properties, ['version', 'releaseNotes', 'migrations'])) return []
  const version = properties.get('version')
  const notes = properties.get('releaseNotes')
  if (!isText(version) || !migratesNothing(properties.get('migrations'))) return []
  const constants = textConstants(file)
  const used = notesConstants(notes, constants)
  if (used === null) return []
  const holes = [[version, 'version'], [notes, 'release notes']]
  for (const name of used) {
    const declaration = constants.get(name)
    if (!usedOnlyIn(file, name, declaration, notes)) return []
    holes.push([declaration.initializer, 'release notes'])
  }
  return holes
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
  if (tags.length !== 1 || !ts.isPropertyAssignment(tags[0])) return []
  const tag = tags[0].initializer
  return isText(tag) && IMAGE.test(tag.text) ? [[tag, 'image tag']] : []
}

const HOLES = { current: currentHoles, manifest: manifestHoles }

/** `text` without its release text, or `text` itself when it isn't the
 * expected shape. */
export function withoutReleaseText(shape, text) {
  const file = parse(text)
  const holes = file ? HOLES[shape](file) : []
  if (holes.length === 0) return text
  let out = text
  for (const [node, name] of holes.sort((a, b) => b[0].getStart(file) - a[0].getStart(file))) {
    out = out.slice(0, node.getStart(file)) + JSON.stringify(`<${name}>`) + out.slice(node.getEnd())
  }
  const left = parse(out)
  return left ? ts.createPrinter({ removeComments: true }).printFile(left) : text
}

function main() {
  const shape = process.argv[2]
  if (!Object.hasOwn(HOLES, shape) || process.argv.length !== 3) {
    console.error('usage: release_text.mjs current|manifest < file')
    return 2
  }
  process.stdout.write(withoutReleaseText(shape, readFileSync(0, 'utf8')))
  return 0
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exit(main())
