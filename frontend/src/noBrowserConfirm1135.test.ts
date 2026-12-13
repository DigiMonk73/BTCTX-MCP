// No browser confirm / alert / prompt boxes remain in app source (#1135):
// every confirmation uses the styled ConfirmDialog instead.
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";

const SRC_ROOT = fileURLToPath(new URL(".", import.meta.url));
const BROWSER_DIALOG =
  /\b(?:window|globalThis|self)\s*(?:\.\s*(?:confirm|alert|prompt)\b|\[\s*["'`](?:confirm|alert|prompt)["'`]\s*\])|(?<![.\w$])(?:confirm|alert|prompt)\s*\(/;

function sourceFiles(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name !== "test") out.push(...sourceFiles(full));
    } else if (/\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name)) {
      out.push(full);
    }
  }
  return out;
}

/** Strip block comments while keeping line numbers intact. */
function withoutBlockComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, (comment) => comment.replace(/[^\n]/g, " "));
}

it("no source file under frontend/src/ calls browser confirm, alert or prompt", () => {
  const hits: string[] = [];
  for (const file of sourceFiles(SRC_ROOT)) {
    const lines = withoutBlockComments(readFileSync(file, "utf8")).split(/\r?\n/);
    lines.forEach((line, idx) => {
      const code = line.replace(/\/\/.*$/, "");
      if (BROWSER_DIALOG.test(code)) {
        hits.push(`${path.relative(SRC_ROOT, file)}:${idx + 1}: ${line.trim()}`);
      }
    });
  }
  expect(hits).toEqual([]);
});
