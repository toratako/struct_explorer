import test from "node:test";
import assert from "node:assert/strict";
import { createTextMatcher } from "../../../../src/catalog/search/matcher.ts";

test("literal field queries share extended operators without accepting fuzzy or cross-field AND matches", () => {
  const rows = [
    ["value_543", "unsigned int"],
    ["value_54", "unsigned int"],
    ["last_link", "Alias *", "struct Shared *"],
    ["reserved", "unsigned int"],
  ];
  const search = (query) => {
    const match = createTextMatcher(query, rows.flat());
    return rows.filter((row) => match(row)).map(([name]) => name);
  };
  for (const [query, expected] of [
    ["VALUE_54 int", ["value_543", "value_54"]],
    ["value_543 last_link", []],
    ["vaule_543", []],
    ["unsigned !reserved", ["value_543", "value_54"]],
    ["=value_54", ["value_54"]],
    ["^last", ["last_link"]],
    ["543$", ["value_543"]],
    ["'value_54", ["value_543", "value_54"]],
    ["=value_54 | =last_link", ["value_54", "last_link"]],
    ['"struct Shared"', ["last_link"]],
    ["last_link !^struct", []],
    ["!int$", ["last_link"]],
    ["|", []],
    ["^", []],
    ["=", []],
    ["!", []],
    ['"', []],
    ["'", []],
  ])
    assert.deepEqual(search(query), expected, query);
});

test("literal highlights cover full substrings, long patterns, repeated occurrences and escaped pipes", () => {
  const text = "long_identifier_".repeat(4);
  const rows = [["count_count", "uint64_t"], [text], ["a|b"]];
  const match = createTextMatcher("count uint64", rows.flat());
  const result = match(rows[0]);
  assert.deepEqual(result.highlights.get("count_count"), [
    [0, 4],
    [6, 10],
  ]);
  assert.deepEqual(result.highlights.get("uint64_t"), [[0, 5]]);
  const longMatch = createTextMatcher(text, rows.flat());
  assert.deepEqual(longMatch(rows[1]).highlights.get(text), [
    [0, text.length - 1],
  ]);
  const pipe = createTextMatcher("'a\\|b", rows.flat());
  assert.deepEqual(pipe(rows[2]).highlights.get("a|b"), [[0, 2]]);
  assert.equal(pipe(rows[0]), undefined);
  assert.equal(
    createTextMatcher("!count", rows.flat())(rows[1]).highlights.size,
    0,
  );
});
