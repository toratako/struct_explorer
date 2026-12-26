import test from "node:test";
import assert from "node:assert/strict";
import * as engine from "../../../../src/catalog/search/engine.ts";

function createTypeSearch(records) {
  const search = engine.createTypeSearch(records);
  return (...query) => search(...query).slice();
}

const records = [
  {
    id: "owner",
    name: "owner_t",
    tag: "owner_s",
    aliases: [],
    fields: [
      { id: "cache", name: "cache_entry_t" },
      { id: "first", name: "child_index_1" },
      { id: "last", name: "child_index_3" },
      { id: "long", name: `${"long_prefix_".repeat(8)}unique_suffix` },
    ],
  },
  {
    id: "cache",
    name: "cache_entry_t",
    tag: "cache_entry_s",
    aliases: ["cache_entry_t", "memory_block_t"],
    fields: [],
  },
  {
    id: "anonymous",
    name: "anonymous struct",
    tag: "",
    aliases: [],
    anonymous: true,
    fields: [{ id: "hidden", name: "hidden_value" }],
  },
];

test("typos, tags and aliases resolve to one result per type", () => {
  const search = createTypeSearch(records);
  assert.equal(search("cache_entyr_t")[0].record.id, "cache");
  assert.equal(search("CACHE_ENTRY_S")[0].record.id, "cache");
  assert.equal(search("memory_blok_t")[0].record.id, "cache");
  const exact = search("cache_entry_t");
  assert.equal(exact[0].record.id, "cache");
  assert.equal(exact[0].field, null);
  assert.equal(exact.filter(({ record }) => record.id === "cache").length, 1);
});

test("the closest field is retained, including matches beyond 60 characters", () => {
  const search = createTypeSearch(records);
  assert.equal(search("child_indx_3")[0].field.id, "last");
  assert.equal(search("unique_suffix")[0].field.id, "long");
  assert.deepEqual(search("zzqx_nonexistent_123456789"), []);
});

test("empty queries preserve order and anonymous filtering without changing data", () => {
  const original = structuredClone(records);
  const search = createTypeSearch(records);
  assert.deepEqual(
    search("  ").map(({ record }) => record.id),
    ["owner", "cache"],
  );
  assert.deepEqual(
    search("").map(({ field }) => field),
    [null, null],
  );
  assert.equal(search("hidden_value").length, 0);
  assert.equal(search("hidden_value", true)[0].record.id, "anonymous");
  assert.equal(search("", true).length, 3);
  assert.deepEqual(records, original);
});

test("ranking keeps the best field and resolves equal scores by type then input order", () => {
  const search = createTypeSearch([
    { ...records[0], fields: [{ id: "field", name: "cache_entry_t" }] },
    { ...records[1], id: "first" },
    { ...records[1], id: "second" },
  ]);
  assert.deepEqual(
    search("cache_entry_t").map(({ record, field }) => [record.id, field?.id]),
    [
      ["first", undefined],
      ["second", undefined],
      ["owner", "field"],
    ],
  );
});

test("equal relevance prefers an exact prefix, without promoting weaker matches", () => {
  const make = (id, name) => ({ id, name, tag: "", aliases: [], fields: [] });
  const search = createTypeSearch([
    make("middle", "long_cache_item"),
    make("prefix", "cache_item"),
    make("exact", "cache"),
    make("typo", "cachx_item"),
  ]);
  assert.deepEqual(
    search("CACHE").map(({ record }) => record.id),
    ["exact", "prefix", "middle", "typo"],
  );
});

test("multi-word AND spans type names and fields and retains the closest field", () => {
  const search = createTypeSearch(records);
  for (const query of ["owner child_indx_3", "child_indx_3\tOWNER"]) {
    const result = search(query);
    assert.equal(result.length, 1);
    assert.equal(result[0].record.id, "owner");
    assert.equal(result[0].field.id, "last");
    assert.deepEqual(result[0].matches.map(({ text }) => text).sort(), [
      "child_index_3",
      "owner_t",
    ]);
  }
  assert.equal(search("child_index_1 unique_suffix")[0].record.id, "owner");
  assert.equal(search("memory_block cache_entry")[0].record.id, "cache");
  assert.deepEqual(search("owner zzqx_nonexistent"), []);
  assert.deepEqual(search("anonymous hidden_value"), []);
  assert.equal(
    search("anonymous hidden_value", true)[0].record.id,
    "anonymous",
  );
});

test("extended exact, prefix, suffix and include operators retain field identity", () => {
  const search = createTypeSearch(records);
  assert.deepEqual(
    search("=cache_entry_t").map(({ record }) => record.id),
    ["cache", "owner"],
  );
  assert.deepEqual(search("=cache_entry"), []);
  assert.deepEqual(search("^entry"), []);
  assert.equal(search("^cache")[0].record.id, "cache");
  assert.equal(search("index_3$")[0].field.id, "last");
  assert.equal(search("'child_index_3")[0].field.id, "last");
  assert.equal(search("^owner =child_index_3")[0].field.id, "last");
});

test("an exact identifier retains original spelling and ranks type aliases ahead of fields", () => {
  const search = createTypeSearch([
    {
      ...records[0],
      fields: [
        { id: "a", name: "PID" },
        { id: "b", name: "pid" },
      ],
    },
    {
      ...records[1],
      aliases: ["Pid"],
      fields: [{ id: "shadow", name: "pID" }],
    },
    { ...records[2], name: "pID" },
  ]);
  assert.deepEqual(
    search("=pId", true).map(({ record, field, matches }) => [
      record.id,
      field?.id,
      matches[0].text,
      matches[0].indices,
    ]),
    [
      ["cache", undefined, "Pid", [[0, 2]]],
      ["anonymous", undefined, "pID", [[0, 2]]],
      ["owner", "a", "PID", [[0, 2]]],
    ],
  );
  assert.equal(search("=PID").length, 2);
});

test("extended OR and exclusions operate on whole types, including aliases and fields", () => {
  const search = createTypeSearch(records);
  assert.deepEqual(
    search("=owner_t | =cache_entry_t | ^owner").map(({ record }) => record.id),
    ["owner", "cache"],
  );
  for (const query of ["!child_index", "!^child", "!index_3$"]) {
    const result = search(query);
    assert.deepEqual(
      result.map(({ record }) => record.id),
      ["cache"],
    );
    assert.deepEqual(result[0].matches, []);
    assert.equal(result[0].field, null);
  }
  assert.equal(search("cache !memory_block")[0].record.id, "owner");
  assert.deepEqual(search("^owner !child_index"), []);
});

test("quoted phrases, escaped pipes and incomplete input preserve search semantics", () => {
  const search = createTypeSearch([
    { ...records[1], aliases: ["shared memory", "a|b"] },
  ]);
  assert.equal(search('="shared memory"')[0].matches[0].text, "shared memory");
  assert.equal(search("'a\\|b")[0].matches[0].text, "a|b");
  assert.deepEqual(search('!"shared memory"'), []);
  for (const query of ["|", "^", "=", "!", '"'])
    assert.deepEqual(search(query), []);
  assert.equal(search("^cache |")[0].record.id, "cache");
});

test("highlight ranges refer to the matched name, alias or field", () => {
  const search = createTypeSearch(records);
  assert.deepEqual(search("^cache")[0].matches, [
    { text: "cache_entry_t", field: null, indices: [[0, 4]] },
  ]);
  assert.deepEqual(search("=memory_block_t")[0].matches, [
    { text: "memory_block_t", field: null, indices: [[0, 13]] },
  ]);
  const result = search("=child_index_3")[0];
  assert.equal(result.matches[0].field.id, result.field.id);
  assert.deepEqual(result.matches[0].indices, [[0, 12]]);
  assert.ok(search("").every(({ matches }) => matches.length === 0));
});
