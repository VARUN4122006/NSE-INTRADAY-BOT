import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import path from "node:path";

test("paper backend source has no Groww order mutation calls", async () => {
  const testDirectory = path.join(
    process.cwd(),
    "src",
    "modules",
    "paperTrading"
  );
  const sourceFiles = [
    "paper-trading.service.ts",
    "paper-trading.repository.ts",
    "paper-trading.controller.ts",
  ];

  for (const sourceFile of sourceFiles) {
    const source = await readFile(path.join(testDirectory, sourceFile), "utf8");
    assert.doesNotMatch(source, /\b(place_order|modify_order|cancel_order)\s*\(/);
  }
});
