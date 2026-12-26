import test from "node:test";
import assert from "node:assert/strict";
import { createSnapshotAssembler } from "../../../src/workspace/snapshot/assembler.ts";

// Pieces split escapes and multibyte characters as well as JSON tokens.
function assemble(json, pieceBytes, partBytes) {
  const bytes = new TextEncoder().encode(json);
  const assembler = createSnapshotAssembler(partBytes);
  for (let i = 0; i < bytes.length; i += pieceBytes)
    assembler.push(bytes.subarray(i, i + pieceBytes));
  return assembler.finish();
}

const record = (i) => ({
  id: `c:@S@type_${i}`,
  name: `配列<${"é".repeat(i % 3)}> [`,
  comment: 'a "quoted" \\ path\\\\ },{ ],[ ',
  fields: Array.from({ length: i % 4 }, (_, j) => ({
    id: `${i}.${j}`,
    bits: [],
  })),
});

test("a snapshot arriving in pieces equals the complete JSON", () => {
  const snapshot = {
    schemaVersion: 1,
    meta: { flags: ["-Da=[", '-Db="{"'], nested: [[1, 2], [3]] },
    records: Array.from({ length: 24 }, (_, i) => record(i)),
    empty: [],
    references: { "c:@F": [{ line: 1, text: "x = y[0];" }], other: [] },
    numbers: [1, -2.5, 3e4, null, true, false],
    sources: { "a.h": "sources/a.json" },
  };
  for (const json of [
    JSON.stringify(snapshot),
    JSON.stringify(snapshot, null, 2),
  ])
    for (const pieceBytes of [1, 7, 64, json.length * 2])
      for (const partBytes of [0, 40, 700, 1 << 20])
        assert.deepEqual(assemble(json, pieceBytes, partBytes), snapshot);
});

test("truncated and malformed snapshots are rejected", () => {
  const json = JSON.stringify({ records: [record(1), record(2), record(3)] });
  for (const invalid of [
    "",
    json.slice(0, -1),
    json.slice(0, json.length / 2),
    json.replace(',"name"', '"name"'),
    `${json}]`,
    json.replace("[", "[,"),
    json.replace("]}]}", "]},]}"),
    json.replace(/\},(?=\{"id":"c:)/, "},,"),
  ])
    for (const partBytes of [0, 1 << 20])
      assert.throws(() => assemble(invalid, 16, partBytes), SyntaxError);
});
