// #1030: a <code> outside .ai-setup (the key file's path in Settings › Connect
// an AI Assistant) took the browser's own monospace, a Courier-like face,
// because only `.ai-setup code` named the app's. The base rule gives every
// <code> the app's mono face, wherever a sentence puts one.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const base = readFileSync(join(__dirname, "components.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

describe("inline code", () => {
  it("takes the app's mono face from the base rules, with no class needed", () => {
    const rule = [...base.matchAll(/([^{}]+)\{([^{}]*)\}/g)].find((m) => m[1].trim() === "code");
    expect(rule?.[2]).toMatch(/font-family:\s*var\(--font-mono\)/);
  });
});
