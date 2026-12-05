import test from "node:test";
import assert from "node:assert/strict";
import {
  createState,
  addType,
  bringToFront,
  expandField,
  expandAll,
  openTypeReference,
  removeType,
  removeTypeWithChildren,
  validateState,
  zoomAt,
} from "../../../src/workspace/graph.ts";

const fixture = {
  meta: { id: "test", commit: "123" },
  records: [
    {
      id: "A",
      name: "parent_t",
      fields: [
        { id: "ab", name: "child", target: "B" },
        { id: "self", target: "A" },
      ],
    },
    { id: "B", name: "child", fields: [{ id: "ba", target: "A" }] },
  ],
};
const map = new Map(fixture.records.map((r) => [r.id, r]));

function openedState(data = fixture) {
  const state = createState(data);
  addType(state, "A");
  expandField(state, map, "A", "ab");
  state.selection = { type: "A", field: null };
  return state;
}

test("new workspaces start empty regardless of available types", () => {
  for (const data of [fixture, { ...fixture, records: [] }]) {
    const state = createState(data);
    assert.deepEqual(state.nodes, []);
    assert.deepEqual(state.edges, []);
    assert.deepEqual(state.zOrder, []);
    assert.equal(state.selection, null);
    assert.deepEqual(validateState(state, data), state);
  }
});

test("cycles and repeated expansions reuse nodes and edges", () => {
  const state = openedState();
  expandField(state, map, "A", "ab");
  expandField(state, map, "A", "ab");
  expandField(state, map, "B", "ba");
  expandField(state, map, "A", "self");
  assert.equal(state.nodes.length, 2);
  assert.equal(state.edges.length, 3);
  assert.equal(expandField(state, map, "B", "missing"), false);
  assert.deepEqual(validateState(state, fixture), state);
});

test("a chosen layout variant opens its edge and survives restoration", () => {
  const data = structuredClone(fixture);
  data.records[0].fields[0].target = null;
  data.records[0].fields[0].targetVariants = ["B", "C"];
  data.records.push({ id: "C", name: "other layout", fields: [] });
  const records = new Map(data.records.map((r) => [r.id, r]));
  const state = createState(data);
  addType(state, "A");
  assert.equal(expandField(state, records, "A", "ab"), false);
  assert.equal(expandField(state, records, "A", "ab", "A"), false);
  assert.equal(expandField(state, records, "A", "ab", "C"), true);
  assert.deepEqual(state.edges, [{ from: "A", field: "ab", to: "C" }]);
  assert.deepEqual(
    validateState(JSON.parse(JSON.stringify(state)), data),
    state,
  );
  addType(state, "B");
  assert.equal(openTypeReference(state, records, "B", "A", "ab"), true);
  assert.deepEqual(state.edges, [{ from: "A", field: "ab", to: "B" }]);
  assert.deepEqual(
    validateState(JSON.parse(JSON.stringify(state)), data),
    state,
  );
});

test("opening a reference adds only its owner and connection, reveals reserved fields and survives saving", () => {
  const data = {
    ...fixture,
    records: [
      ...fixture.records,
      {
        id: "C",
        name: "parent",
        fields: [
          { id: "cb", target: "B", reserved: true },
          { id: "ca", target: "A" },
        ],
      },
    ],
  };
  const records = new Map(data.records.map((r) => [r.id, r]));
  const state = openedState(data);
  const original = structuredClone(state);
  assert.equal(openTypeReference(state, records, "B", "C", "cb"), true);
  assert.deepEqual(state.nodes.slice(0, 2), original.nodes);
  assert.equal(state.nodes.length, 3);
  assert.deepEqual(state.edges, [
    ...original.edges,
    { from: "C", field: "cb", to: "B" },
  ]);
  assert.deepEqual(state.selection, { type: "C", field: "cb" });
  assert.deepEqual(state.view, original.view);
  assert.deepEqual(state.expanded, ["C"]);
  assert.equal(state.showReserved, true);
  assert.deepEqual(
    validateState(JSON.parse(JSON.stringify(state)), data),
    state,
  );
  const opened = structuredClone(state);
  assert.equal(openTypeReference(state, records, "B", "C", "cb"), true);
  assert.deepEqual(state, opened);
  for (const [target, owner, field] of [
    ["A", "C", "cb"],
    ["B", "C", "missing"],
    ["B", "missing", "cb"],
    ["missing", "C", "cb"],
  ])
    assert.equal(
      openTypeReference(state, records, target, owner, field),
      false,
    );
  assert.deepEqual(state, opened);
  assert.equal(openTypeReference(state, records, "A", "A", "self"), true);
  assert.equal(state.nodes.length, 3);
  assert.deepEqual(state.edges.at(-1), { from: "A", field: "self", to: "A" });
});

test("bulk expansion visits only the selected graph and reuses cycles and shared targets", () => {
  const data = {
    ...fixture,
    records: [
      ...fixture.records,
      {
        id: "C",
        fields: [
          { id: "ca", target: "A" },
          { id: "cb", target: "B" },
          { id: "hidden", target: "R", reserved: true },
          { id: "missing", target: "missing" },
        ],
      },
      { id: "R", fields: [] },
      { id: "other", fields: [{ id: "other-r", target: "R" }] },
    ],
  };
  const records = new Map(data.records.map((r) => [r.id, r]));
  const state = openedState(data);
  addType(state, "C");
  addType(state, "other");
  state.selection = { type: "C", field: null };
  const before = structuredClone(state);
  assert.equal(expandAll(state, records, "C"), true);
  assert.deepEqual(state.expanded, ["C", "A", "B"]);
  assert.deepEqual(state.nodes, before.nodes);
  assert.equal(state.edges.length, 5);
  assert.deepEqual(state.selection, before.selection);
  assert.deepEqual(state.view, before.view);
  const expanded = structuredClone(state);
  assert.equal(expandAll(state, records, "C"), false);
  assert.deepEqual(state, expanded);
  assert.equal(expandAll(state, records, "unknown"), false);
  state.showReserved = true;
  assert.equal(expandAll(state, records, "C"), true);
  assert.equal(state.nodes.filter((n) => n.type === "R").length, 1);
  assert.equal(state.edges.filter((e) => e.to === "R").length, 1);
  assert.deepEqual(
    validateState(JSON.parse(JSON.stringify(state)), data),
    state,
  );
});

test("automatic arrangement survives roundtrips and requires a boolean", () => {
  const state = openedState();
  for (const autoArrange of [false, true])
    assert.equal(
      validateState(
        JSON.parse(JSON.stringify({ ...state, autoArrange })),
        fixture,
      ).autoArrange,
      autoArrange,
    );
  delete state.autoArrange;
  assert.throws(() => validateState(state, fixture));
  for (const autoArrange of [null, 0, "false", {}])
    assert.throws(() => validateState({ ...state, autoArrange }, fixture));
});

test("layout methods survive workspace roundtrips and missing or unknown values are rejected", () => {
  const state = openedState();
  for (const layoutMethod of [
    "standard",
    "network-simplex",
    "coffman-graham",
    "longest-path",
  ])
    assert.equal(
      validateState({ ...state, layoutMethod }, fixture).layoutMethod,
      layoutMethod,
    );
  delete state.layoutMethod;
  assert.throws(() => validateState(state, fixture));
  for (const layoutMethod of ["future-layout", "toString", {}, null])
    assert.throws(() => validateState({ ...state, layoutMethod }, fixture));
});

test("removing a type also removes incoming/outgoing edges and stale selection", () => {
  const state = openedState();
  state.selection = { type: "B", field: "ba" };
  state.expanded = ["B"];
  expandField(state, map, "B", "ba");
  removeType(state, "B");
  assert.equal(state.edges.length, 0);
  assert.deepEqual(state.expanded, []);
  assert.equal(state.selection.type, "A");
  removeType(state, "A");
  assert.equal(state.selection, null);
  assert.deepEqual(state.zOrder, []);
});

function connectedState(links) {
  const data = {
    meta: fixture.meta,
    records: Object.entries(links).map(([id, targets]) => ({
      id,
      fields: targets.map((target, index) => ({
        id: `${id}-${index}`,
        target,
      })),
    })),
  };
  const records = new Map(data.records.map((r) => [r.id, r]));
  const state = createState(data);
  for (const record of data.records) addType(state, record.id);
  for (const record of data.records)
    for (const field of record.fields)
      expandField(state, records, record.id, field.id);
  state.expanded = data.records.map((r) => r.id);
  return { data, state };
}

test("branch removal deletes internal diamonds and cycles, cleans saved state and leaves unrelated cards", () => {
  const { data, state } = connectedState({
    root: ["left", "right"],
    left: ["join"],
    right: ["join"],
    join: ["root", "join"],
    outside: ["root"],
    unrelated: ["leaf"],
    leaf: [],
  });
  state.selection = { type: "join", field: "join-0" };
  state.zOrder.reverse();
  const view = structuredClone(state.view);
  removeTypeWithChildren(state, "root");
  assert.deepEqual(
    state.nodes.map((n) => n.type),
    ["outside", "unrelated", "leaf"],
  );
  assert.deepEqual(state.zOrder, ["leaf", "unrelated", "outside"]);
  assert.deepEqual(state.expanded, ["outside", "unrelated", "leaf"]);
  assert.deepEqual(state.edges, [
    { from: "unrelated", field: "unrelated-0", to: "leaf" },
  ]);
  assert.deepEqual(state.selection, { type: "outside", field: null });
  assert.deepEqual(state.view, view);
  assert.deepEqual(
    validateState(JSON.parse(JSON.stringify(state)), data),
    state,
  );
});

test("branch removal retains shared descendants and their cycles, including children also reached directly from the root", () => {
  const { data, state } = connectedState({
    root: ["private", "tail"],
    private: ["shared"],
    shared: ["child", "root"],
    child: ["tail"],
    tail: ["shared"],
    outside: ["shared"],
  });
  state.selection = { type: "child", field: "child-0" };
  removeTypeWithChildren(state, "root");
  assert.deepEqual(
    state.nodes.map((n) => n.type),
    ["shared", "child", "tail", "outside"],
  );
  assert.deepEqual(
    state.edges.map((e) => [e.from, e.to]),
    [
      ["shared", "child"],
      ["child", "tail"],
      ["tail", "shared"],
      ["outside", "shared"],
    ],
  );
  assert.deepEqual(state.selection, { type: "child", field: "child-0" });
  assert.deepEqual(
    validateState(JSON.parse(JSON.stringify(state)), data),
    state,
  );
});

test("branch removal follows opened connections and ignores missing roots", () => {
  const { state } = connectedState({ root: ["child"], child: [] });
  state.edges = [];
  state.selection = { type: "root", field: null };
  const before = structuredClone(state);
  removeTypeWithChildren(state, "missing");
  assert.deepEqual(state, before);
  removeTypeWithChildren(state, "root");
  assert.deepEqual(
    state.nodes.map((n) => n.type),
    ["child"],
  );
  removeTypeWithChildren(state, "child");
  assert.deepEqual(state.nodes, []);
  assert.deepEqual(state.zOrder, []);
  assert.deepEqual(state.expanded, []);
  assert.equal(state.selection, null);
});

test("activation changes only stacking order and survives workspace roundtrips", () => {
  const state = openedState();
  const nodes = structuredClone(state.nodes);
  assert.equal(bringToFront(state, "A"), true);
  assert.deepEqual(state.zOrder, ["B", "A"]);
  assert.deepEqual(state.nodes, nodes);
  assert.equal(bringToFront(state, "A"), false);
  assert.equal(bringToFront(state, "missing"), false);
  assert.deepEqual(
    validateState(JSON.parse(JSON.stringify(state)), fixture).zOrder,
    ["B", "A"],
  );
  removeType(state, "A");
  assert.deepEqual(state.zOrder, ["B"]);
  addType(state, "A");
  assert.deepEqual(state.zOrder, ["B", "A"]);
});

test("missing and invalid stacking orders are rejected", () => {
  const state = openedState();
  delete state.zOrder;
  assert.throws(() => validateState(state, fixture));
  for (const order of [null, ["A"], ["A", "A"], ["B", "missing"], "A,B"])
    assert.throws(() => validateState({ ...state, zOrder: order }, fixture));
});

test("import validates version, graph connectivity, coordinates and unique nodes", () => {
  for (const mutate of [
    (s) => {
      s.commit = "other";
    },
    (s) => {
      s.dataset = "other";
    },
    (s) => {
      s.nodes[0].x = Infinity;
    },
    (s) => {
      s.nodes[0].type = "unknown";
    },
    (s) => {
      s.nodes.push(s.nodes[0]);
    },
    (s) => {
      s.edges[0].to = "A";
    },
    (s) => {
      s.edges.push(s.edges[0]);
    },
    (s) => {
      s.selection.field = "missing";
    },
    (s) => {
      s.view.zoom = 0;
    },
  ]) {
    const state = openedState();
    mutate(state);
    assert.throws(() => validateState(state, fixture));
  }
});

test("workspace roundtrip keeps view, reserved visibility and expansion", () => {
  const state = openedState();
  state.expanded = ["A"];
  state.showReserved = true;
  state.view = { x: -250, y: 85, zoom: 0.75 };
  const loaded = validateState(JSON.parse(JSON.stringify(state)), fixture);
  assert.deepEqual(loaded.nodes, state.nodes);
  assert.deepEqual(loaded.edges, state.edges);
  assert.deepEqual(loaded.expanded, ["A"]);
  assert.deepEqual(loaded.view, state.view);
  assert.equal(loaded.showReserved, true);
});

test("import rejects malformed JSON values before using graph objects", () => {
  for (const input of [null, [], "workspace", 1, false]) {
    assert.throws(() => validateState(input, fixture));
  }
  for (const [key, value] of [
    ["nodes", [null]],
    ["nodes", [{ type: "A", x: "50", y: 20 }]],
    ["edges", [null]],
    ["edges", [{ from: "A", field: {}, to: "B" }]],
    ["view", []],
    ["selection", { type: "A", field: false }],
    ["selection", { type: ["A"] }],
    ["selection", undefined],
    ["selection", { type: "A" }],
    ["expanded", undefined],
    ["expanded", ["unknown"]],
    ["expanded", ["A", "A"]],
    ["showReserved", undefined],
    ["showReserved", "true"],
    ["zOrder", ["A", 1]],
  ]) {
    assert.throws(() =>
      validateState({ ...openedState(), [key]: value }, fixture),
    );
  }
});

test("zoom holds the point under the cursor fixed, including at zoom limits", () => {
  const before = { x: 20, y: -30, zoom: 0.8 };
  for (const factor of [0.001, 0.5, 1.2, 10]) {
    const after = zoomAt(before, before.zoom * factor, 150, 250);
    assert.ok(
      Math.abs((150 - before.x) / before.zoom - (150 - after.x) / after.zoom) <
        1e-9,
    );
    assert.ok(
      Math.abs((250 - before.y) / before.zoom - (250 - after.y) / after.zoom) <
        1e-9,
    );
    assert.ok(after.zoom >= 0.15 && after.zoom <= 2);
  }
});
