import test from "node:test";
import assert from "node:assert/strict";
import Fuse from "fuse.js";
import { createTypeSearch } from "../../../../src/catalog/search/engine.ts";
import { searchOptions } from "../../../../src/catalog/search/query.ts";

// A fixed sequence, so that a failure can be repeated.
let state = 1;
const below = (limit) =>
  Math.floor(((state = (state * 48271) % 0x7fffffff) / 0x7fffffff) * limit);
const pick = (items) => items[below(items.length)];

const words = [
  "task",
  "list_head",
  "aaaa",
  "aab",
  "ptr",
  "x",
  "größe",
  "构造体",
  "😀",
  "anonymous struct",
  "base::internal::WeakReferenceOwner",
];
const createName = () =>
  Array.from({ length: 1 + below(4) }, () => pick(words)).join(pick("_: "));

function misspell(text) {
  const letters = [...text];
  for (let edits = below(4); edits > 0; edits--)
    letters.splice(below(letters.length + 1), below(2), pick(["", "a", "é"]));
  return letters.join("");
}

test("results and their order follow Fuse's scores for names and multi-word queries", () => {
  const names = Array.from({ length: 160 }, createName);
  const singles = names.map((name, i) => ({ id: `${i}`, name, fields: [] }));
  const owners = Array.from({ length: 40 }, (_, i) => ({
    id: `${i}`,
    name: names[i],
    fields: names
      .slice(40 + i * 3, 43 + i * 3)
      .map((name, j) => ({ id: `${i}.${j}`, name })),
  }));
  const complete = (records) =>
    records.map((record) => ({ ...record, tag: "", aliases: [] }));
  const searchSingles = createTypeSearch(complete(singles));
  const searchOwners = createTypeSearch(complete(owners));
  const terms = new Fuse(singles, {
    ...searchOptions,
    keys: ["name"],
    useExtendedSearch: true,
  });
  const tokens = new Fuse(
    owners.map(({ id, name, fields }) => ({
      id,
      texts: [name, ...fields.map((field) => field.name)],
    })),
    {
      ...searchOptions,
      keys: ["texts"],
      useTokenSearch: true,
      tokenMatch: "all",
      tokenize: /\S+/gu,
    },
  );

  function compare(query, results, expected) {
    const scores = new Map(expected.map(({ item, score }) => [item.id, score]));
    const ids = results.map(({ record }) => record.id);
    assert.deepEqual(ids.toSorted(), [...scores.keys()].sort(), query);
    const ranked = ids.map((id) => scores.get(id));
    assert.deepEqual(
      ranked,
      ranked.toSorted((a, b) => a - b),
      query,
    );
  }

  for (let i = 0; i < 40; i++) {
    const text = misspell(pick(names));
    const start = below(text.length);
    const part = text.slice(start, start + 1 + below(9));
    for (const phrase of [text, part]) {
      const query = `"${phrase}"`;
      const expected = terms.search(query);
      const results = searchSingles(query).slice();
      compare(query, results, expected);
      const indices = new Map(
        expected.map(({ item, matches }) => [item.id, matches[0].indices]),
      );
      for (const { record, matches } of results)
        assert.deepEqual(matches[0].indices, indices.get(record.id), query);
    }
    const pair = `${pick(words)} ${misspell(pick(words))}`;
    for (const query of [pair.trim(), `${pair} ${part}`.trim()])
      // Misspelling can remove a word. A single one is not weighted.
      if (/\s/u.test(query))
        compare(query, searchOwners(query).slice(), tokens.search(query));
  }
});
