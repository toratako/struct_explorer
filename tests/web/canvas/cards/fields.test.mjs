import test from "node:test";
import assert from "node:assert/strict";
import { cardFields } from "../../../../src/canvas/cards/fields.ts";

const record = {
  id: "large",
  fields: Array.from({ length: 545 }, (_, i) => ({
    id: String(i),
    name: `field_${i}`,
    type: i === 544 ? "Alias *" : "int",
    canonicalType: i === 544 ? "struct Item *" : "int",
    target: i >= 540 ? "item" : null,
    reserved: i === 540,
  })),
};
const state = { showReserved: false, expanded: [] };

test("field filters reach past the first page, respect reserved fields and search canonical types", () => {
  assert.equal(cardFields(record, state).fields.length, 10);
  assert.equal(cardFields(record, state, { limit: 35 }).fields.length, 35);
  assert.equal(
    cardFields(record, { ...state, expanded: [record.id] }).fields.length,
    544,
  );
  assert.deepEqual(
    cardFields(record, state, { query: " STRUCT item " }).fields.map(
      (f) => f.id,
    ),
    ["544"],
  );
  assert.deepEqual(
    cardFields(record, state, { linkedOnly: true }).fields.map((f) => f.id),
    ["541", "542", "543", "544"],
  );
  assert.equal(
    cardFields(record, { ...state, showReserved: true }, { linkedOnly: true })
      .total,
    5,
  );
  assert.equal(
    cardFields(record, state, { query: "field_1", linkedOnly: true }).total,
    0,
  );
});

test("field matches keep declaration order and carry name and canonical-type highlights through paging", () => {
  const matches = cardFields(record, state, {
    query: "=field_544 | =field_2",
    limit: 1,
  });
  assert.deepEqual(
    matches.fields.map((field) => field.id),
    ["2"],
  );
  assert.equal(matches.total, 2);
  const canonical = cardFields(record, state, {
    query: "field_544 struct Item",
  });
  assert.deepEqual(
    canonical.fields.map((field) => field.id),
    ["544"],
  );
  assert.deepEqual(canonical.highlights.get("544").get("field_544"), [[0, 8]]);
  assert.deepEqual(canonical.highlights.get("544").get("struct Item *"), [
    [0, 5],
    [7, 10],
  ]);
});

const linked = {
  id: "linked",
  kind: "struct",
  fields: Array.from({ length: 64 }, (_, i) => ({
    id: String(i),
    name: `field_${i}`,
    type: "Item *",
    target: "item",
  })),
};
const ids = (content) => content.fields.map((field) => field.id);

test("collapsed cards retain connected rows in declaration order with gaps for omitted matches", () => {
  const content = cardFields(
    linked,
    state,
    {},
    false,
    new Set(["63", "12", "40", "3"]),
  );
  assert.deepEqual(ids(content), [
    "0",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "12",
    "40",
    "63",
  ]);
  assert.equal(content.total, 64);
  assert.equal(content.gaps[10], 2);
  assert.equal(content.gaps[11], 27);
  assert.equal(content.gaps[12], 22);
  assert.equal(content.gaps.at(-1), 0);
  // Referenced types alone do not pin every pointer field.
  const disconnected = cardFields(linked, state);
  assert.equal(disconnected.fields.length, 10);
  assert.equal(disconnected.gaps.at(-1), 54);
});

test("next pages add unseen matches without counting already connected rows twice", () => {
  const connected = new Set(["12", "40", "63"]);
  const first = cardFields(linked, state, {}, false, connected);
  assert.equal(first.nextLimit, 36);
  const next = cardFields(
    linked,
    state,
    { limit: first.nextLimit },
    false,
    connected,
  );
  assert.equal(next.fields.length - first.fields.length, 25);
  assert.deepEqual(ids(next).slice(-4), ["34", "35", "40", "63"]);
  const third = cardFields(
    linked,
    state,
    { limit: next.nextLimit },
    false,
    connected,
  );
  assert.equal(third.fields.length - next.fields.length, 25);
  const last = cardFields(
    linked,
    state,
    { limit: third.nextLimit },
    false,
    connected,
  );
  assert.deepEqual(last.fields, linked.fields);
  assert.ok(last.gaps.every((gap) => gap === 0));
});

test("search and reserved-field filters take precedence over connected rows", () => {
  const connected = new Set(["40"]);
  const matching = cardFields(
    linked,
    state,
    { query: "Item", limit: 25 },
    false,
    connected,
  );
  assert.equal(matching.fields.length, 26);
  assert.equal(matching.fields.at(-1).id, "40");
  assert.equal(matching.gaps[25], 15);
  assert.equal(matching.gaps.at(-1), 23);
  const excluded = cardFields(
    linked,
    state,
    { query: "field_1", limit: 25 },
    false,
    connected,
  );
  assert.equal(excluded.total, 11);
  assert.ok(!ids(excluded).includes("40"));
  // Search exclusions do not become omission markers.
  assert.ok(excluded.gaps.every((gap) => gap === 0));
  const reserved = {
    ...linked,
    fields: linked.fields.map((field) => ({
      ...field,
      reserved: field.id === "40",
    })),
  };
  assert.ok(
    !ids(cardFields(reserved, state, {}, false, connected)).includes("40"),
  );
  assert.ok(
    ids(
      cardFields(
        reserved,
        { ...state, showReserved: true },
        {},
        false,
        connected,
      ),
    ).includes("40"),
  );
});
