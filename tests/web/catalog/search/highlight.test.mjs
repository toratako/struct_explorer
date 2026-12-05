import test from "node:test";
import assert from "node:assert/strict";
import { highlightMatch } from "../../../../src/catalog/search/highlight.ts";

test("highlighting merges unordered overlapping ranges without repeating text", () => {
  const indices = [
    [4, 6],
    [0, 2],
    [2, 4],
    [9, 9],
  ];
  const original = structuredClone(indices);
  assert.equal(
    highlightMatch("cache_item_t", indices),
    "<mark>cache_i</mark>te<mark>m</mark>_t",
  );
  assert.deepEqual(indices, original);
});

test("both highlighted and ordinary dataset text are escaped as HTML", () => {
  assert.equal(
    highlightMatch('<img src="x">&', [[1, 3]]),
    "&lt;<mark>img</mark> src=&quot;x&quot;&gt;&amp;",
  );
  assert.equal(highlightMatch("<&'", []), "&lt;&amp;&#39;");
});
