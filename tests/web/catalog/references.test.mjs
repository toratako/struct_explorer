import test from "node:test";
import assert from "node:assert/strict";
import {
  filterTypeReferences,
  indexTypeReferences,
} from "../../../src/catalog/references.ts";

test("both containing declarations are listed without code references", () => {
  const policy = { id: "policy", name: "policy_t", fields: [{ id: "raw" }] };
  const request = {
    id: "request",
    name: "request_t",
    fields: [
      { id: "request-policy", name: "access_policy", target: policy.id },
    ],
  };
  const audit = {
    id: "audit",
    name: "audit_t",
    fields: [{ id: "audit-policy", name: "policy", target: policy.id }],
  };
  const groups = indexTypeReferences(
    new Map([policy, request, audit].map((record) => [record.id, record])),
  ).get(policy.id);
  assert.deepEqual(
    groups.flatMap(({ record, fields }) =>
      fields.map((field) => `${record.name}.${field.name}`),
    ),
    ["audit_t.policy", "request_t.access_policy"],
  );
});

test("reference search matches owners and paths as groups, or individual member names", () => {
  const groups = [
    {
      record: {
        id: "container",
        name: "container_t",
        location: { file: "include/container.h" },
      },
      fields: [
        { id: "primary", name: "primary" },
        { id: "backup", name: "backup" },
      ],
    },
    {
      record: {
        id: "queue",
        name: "queue_t",
        location: { file: "src/queue.h" },
      },
      fields: [
        { id: "head", name: "head" },
        { id: "backup", name: "backup_head" },
      ],
    },
  ];
  const original = structuredClone(groups);
  const search = (query) =>
    filterTypeReferences(groups, query).map(({ record, fields }) => ({
      record,
      fields,
    }));
  assert.deepEqual(search(" CONTAINER_T "), [groups[0]]);
  assert.deepEqual(search("INCLUDE/CONTAINER.H"), [groups[0]]);
  assert.deepEqual(search("PRIMARY"), [
    { record: groups[0].record, fields: [groups[0].fields[0]] },
  ]);
  assert.deepEqual(search("backup"), [
    { record: groups[0].record, fields: [groups[0].fields[1]] },
    { record: groups[1].record, fields: [groups[1].fields[1]] },
  ]);
  assert.deepEqual(filterTypeReferences(groups, "no_match"), []);
  assert.deepEqual(filterTypeReferences(groups, "   "), original);
  assert.deepEqual(groups, original);
});

test("reference AND and exclusions operate on one member with its owner and path", () => {
  const record = {
    id: "queue",
    name: "queue_t",
    location: { file: "include/queue.h" },
  };
  const fields = [
    { id: "head", name: "head" },
    { id: "reserved", name: "reserved_head" },
  ];
  const groups = [{ record, fields }];
  const search = (query) =>
    filterTypeReferences(groups, query).flatMap(({ fields }) =>
      fields.map((field) => field.id),
    );
  assert.deepEqual(search("queue_t head !reserved"), ["head"]);
  assert.deepEqual(search("'include/ =head"), ["head"]);
  assert.deepEqual(search("=head =reserved_head"), []);
  assert.deepEqual(search("!^reserved"), ["head"]);
  assert.deepEqual(search("!head$"), []);
  assert.deepEqual(search("!queue"), []);
  assert.deepEqual(search("=head | =reserved_head"), ["head", "reserved"]);
  const [matched] = filterTypeReferences(groups, "^queue 'include/ =head");
  assert.deepEqual(matched.highlights.get("queue_t"), [[0, 4]]);
  assert.deepEqual(matched.highlights.get("include/queue.h"), [[0, 7]]);
  assert.deepEqual(matched.highlights.get("head"), [[0, 3]]);
  assert.ok(!matched.highlights.has("reserved_head"));
});

test("fuzzy references remain alongside exact hits, ranking groups by their best member without reordering fields", () => {
  const group = (id, names) => ({
    record: { id, name: id, location: { file: "include/model.h" } },
    fields: names.map((name) => ({ id: name, name })),
  });
  const groups = [
    group("a_typo", ["cachx_entry"]),
    group("b_middle", ["long_cache_entry"]),
    group("c_exact", ["cache_extra", "cache"]),
    group("d_prefix", ["cache_entry"]),
  ];
  const result = filterTypeReferences(groups, "cache");
  assert.deepEqual(
    result.map(({ record }) => record.id),
    ["c_exact", "d_prefix", "b_middle", "a_typo"],
  );
  assert.deepEqual(
    result[0].fields.map(({ name }) => name),
    ["cache_extra", "cache"],
  );
  assert.ok(result.at(-1).highlights.get("cachx_entry").length);
  assert.deepEqual(
    filterTypeReferences(groups, "'cache").map(({ record }) => record.id),
    ["c_exact", "d_prefix", "b_middle"],
  );
});

test("every layout variant retains its incoming member references", () => {
  const small = { id: "small", name: "Item", fields: [] };
  const large = { id: "large", name: "Item", fields: [] };
  const field = {
    id: "item",
    target: null,
    targetVariants: ["small", "large", "small", "missing"],
  };
  const owner = { id: "owner", name: "Owner", fields: [field] };
  const incoming = indexTypeReferences(
    new Map([small, large, owner].map((r) => [r.id, r])),
  );
  assert.deepEqual(incoming.get("small"), [{ record: owner, fields: [field] }]);
  assert.deepEqual(incoming.get("large"), [{ record: owner, fields: [field] }]);
  assert.equal(incoming.has("missing"), false);
});

test("reverse references group direct field occurrences by identity, including pointers, arrays and self references", () => {
  const records = new Map([
    [
      "target",
      {
        id: "target",
        name: "target_t",
        fields: [{ id: "self", target: "target" }],
      },
    ],
    [
      "owner",
      {
        id: "owner",
        name: "owner_t",
        fields: [
          {
            id: "value",
            type: "alias_t",
            target: "target",
            relation: "embedded",
          },
          {
            id: "pointer",
            type: "target_t *",
            target: "target",
            relation: "pointer",
          },
          {
            id: "array",
            type: "target_t[4]",
            target: "target",
            relation: "array",
            reserved: true,
          },
          { id: "scalar", type: "target_t", target: null },
          { id: "missing", target: "missing" },
        ],
      },
    ],
    [
      "ancestor",
      {
        id: "ancestor",
        name: "ancestor_t",
        fields: [{ id: "owner", target: "owner" }],
      },
    ],
  ]);
  const incoming = indexTypeReferences(records);
  assert.deepEqual(
    incoming
      .get("target")
      .map(({ record, fields }) => [record.id, fields.map((f) => f.id)]),
    [
      ["owner", ["value", "pointer", "array"]],
      ["target", ["self"]],
    ],
  );
  assert.equal(incoming.has("missing"), false);
  assert.equal(incoming.has("ancestor"), false);
  assert.deepEqual(
    incoming.get("owner").map(({ record }) => record.id),
    ["ancestor"],
  );
});
