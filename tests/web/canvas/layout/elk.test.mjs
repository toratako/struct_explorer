import test from "node:test";
import assert from "node:assert/strict";
import ELK from "elkjs/lib/elk.bundled.js";
import {
  createElkGraph,
  readElkPositions,
} from "../../../../src/canvas/layout/elk.ts";

const elk = new ELK({ algorithms: ["layered"] });
const methods = ["network-simplex", "coffman-graham", "longest-path"];

async function check(method, nodes, edges) {
  const input = { method, nodes, edges, aspectRatio: 1.4 };
  const before = structuredClone(input);
  const graph = await elk.layout(createElkGraph(input));
  const result = readElkPositions(graph, nodes);
  assert.equal(result.size, nodes.length);
  for (let i = 0; i < nodes.length; i++) {
    const a = { ...nodes[i], ...result.get(nodes[i].id) };
    assert.ok(Number.isFinite(a.x) && Number.isFinite(a.y));
    for (let j = i + 1; j < nodes.length; j++) {
      const b = { ...nodes[j], ...result.get(nodes[j].id) };
      assert.ok(
        a.x + a.width <= b.x ||
          b.x + b.width <= a.x ||
          a.y + a.height <= b.y ||
          b.y + b.height <= a.y,
        `${a.id} overlaps ${b.id}`,
      );
    }
  }
  assert.deepEqual(input, before);
  assert.deepEqual(
    readElkPositions(await elk.layout(createElkGraph(input)), nodes),
    result,
  );
  return result;
}

for (const method of methods) {
  test(`${method} places branches, merges and variable card heights without overlap`, async () => {
    const nodes = ["root", "a", "b", "shared", "alone"].map((id, i) => ({
      id,
      width: 400,
      height: [350, 1800, 120, 600, 800][i],
    }));
    const edges = [
      ["root", "a"],
      ["root", "b"],
      ["a", "shared"],
      ["b", "shared"],
    ].map(([from, to]) => ({ from, to }));
    const positions = await check(method, nodes, edges);
    assert.ok(positions.get("root").x < positions.get("a").x);
    assert.ok(positions.get("a").x < positions.get("shared").x);
  });
  test(`${method} handles cycles, self loops and multiple fields targeting the same type`, async () => {
    const nodes = ["a", "b", "c"].map((id) => ({
      id,
      width: 400,
      height: 500,
    }));
    const edges = [
      ["a", "b"],
      ["a", "b"],
      ["b", "c"],
      ["c", "a"],
      ["a", "a"],
    ].map(([from, to]) => ({ from, to }));
    await check(method, nodes, edges);
  });
}

test("Coffman–Graham bounds columns and reduces a broad fan-out's height", async () => {
  const nodes = Array.from({ length: 13 }, (_, i) => ({
    id: String(i),
    width: 400,
    height: 400,
  }));
  const edges = nodes.slice(1).map((n) => ({ from: "0", to: n.id }));
  const simplex = await check("network-simplex", nodes, edges);
  const bounded = await check("coffman-graham", nodes, edges);
  const columns = new Map();
  for (const position of bounded.values())
    columns.set(position.x, (columns.get(position.x) ?? 0) + 1);
  assert.ok(Math.max(...columns.values()) <= 4);
  assert.ok(
    Math.max(...[...bounded.values()].map((p) => p.y)) <
      Math.max(...[...simplex.values()].map((p) => p.y)),
  );
});

test("Longest Path aligns sinks while Network Simplex keeps a short branch near its source", async () => {
  const nodes = ["root", "a", "b", "end", "short"].map((id) => ({
    id,
    width: 400,
    height: 300,
  }));
  const edges = [
    ["root", "a"],
    ["a", "b"],
    ["b", "end"],
    ["root", "short"],
  ].map(([from, to]) => ({ from, to }));
  const longest = await check("longest-path", nodes, edges);
  const simplex = await check("network-simplex", nodes, edges);
  assert.equal(longest.get("short").x, longest.get("end").x);
  assert.ok(simplex.get("short").x < simplex.get("end").x);
});

test("empty graphs and invalid dimensions or results are handled explicitly", async () => {
  const input = {
    method: "network-simplex",
    nodes: [],
    edges: [],
    aspectRatio: 1,
  };
  assert.deepEqual(
    readElkPositions(await elk.layout(createElkGraph(input)), []),
    new Map(),
  );
  assert.throws(() =>
    createElkGraph({ ...input, nodes: [{ id: "a", width: 400, height: NaN }] }),
  );
  assert.throws(() =>
    readElkPositions(
      { id: "workspace", children: [{ id: "a", x: 4, y: Infinity }] },
      [{ id: "a" }],
    ),
  );
  assert.throws(() =>
    readElkPositions({ id: "workspace", children: [] }, [{ id: "a" }]),
  );
});
