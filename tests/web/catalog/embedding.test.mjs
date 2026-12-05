import test from "node:test";
import assert from "node:assert/strict";
import { embeddingPaths } from "../../../src/catalog/embedding.ts";
import { indexTypeReferences } from "../../../src/catalog/references.ts";

const field = (id, target, relation = "embedded") => ({ id, target, relation });
const record = (id, fields) => ({ id, name: id, fields });
const index = (records) =>
  indexTypeReferences(new Map(records.map((r) => [r.id, r])));

test("embedded paths keep distinct members and stop at pointers, arrays and cycles", () => {
  const incoming = index([
    record("base", [field("bad-cycle", "outer")]),
    record("middle", [field("base", "base"), field("other", "base")]),
    record("outer", [
      field("middle", "middle"),
      field("ptr", "base", "pointer"),
      field("arr", "base", "array"),
    ]),
  ]);
  const result = embeddingPaths(incoming, "base");
  assert.deepEqual(result.paths, [
    [{ owner: "middle", field: "base" }],
    [{ owner: "middle", field: "other" }],
    [
      { owner: "middle", field: "base" },
      { owner: "outer", field: "middle" },
    ],
    [
      { owner: "middle", field: "other" },
      { owner: "outer", field: "middle" },
    ],
  ]);
  assert.equal(result.truncated, false);
});

test("large embedding graphs report actual truncation at path and depth limits", () => {
  const incoming = index([
    record("a", []),
    record("b", [field("a", "a")]),
    record("c", [field("b", "b")]),
  ]);
  assert.equal(embeddingPaths(incoming, "a", 2).truncated, false);
  assert.equal(embeddingPaths(incoming, "a", 1).truncated, true);
  assert.equal(embeddingPaths(incoming, "a", 100, 1).truncated, true);
  assert.equal(embeddingPaths(incoming, "missing").paths.length, 0);
});
