import test from "node:test";
import assert from "node:assert/strict";
import { layoutNodes } from "../../../../src/canvas/layout/standard.ts";
import { NODE_WIDTH } from "../../../../src/workspace/graph.ts";

function check(ids, links, sizes) {
  const nodes = ids.map((type, i) => ({ type, x: 100 - i * 5, y: 25 + i }));
  const edges = links.map(([from, to]) => ({ from, to }));
  const heights = new Map(ids.map((id, i) => [id, sizes[i]]));
  const snapshot = structuredClone({ nodes, edges });
  const result = layoutNodes(nodes, edges, heights);
  assert.equal(result.size, nodes.length);
  for (const [id, p] of result) {
    assert.ok(Number.isFinite(p.x) && Number.isFinite(p.y));
    for (const [other, q] of result)
      if (other !== id) {
        assert.ok(
          p.x + NODE_WIDTH <= q.x ||
            q.x + NODE_WIDTH <= p.x ||
            p.y + heights.get(id) <= q.y ||
            q.y + heights.get(other) <= p.y,
          `${id} overlaps ${other}`,
        );
      }
  }
  assert.deepEqual({ nodes, edges }, snapshot);
  assert.deepEqual(
    layoutNodes(
      nodes.map((n) => ({ ...n, x: -999, y: 1000 })),
      edges,
      heights,
    ),
    result,
  );
  return result;
}

test("branches and shared children are ranked left to right using real heights", () => {
  const p = check(
    ["root", "a", "b", "shared"],
    [
      ["root", "a"],
      ["root", "b"],
      ["a", "shared"],
      ["b", "shared"],
    ],
    [450, 900, 120, 300],
  );
  assert.ok(p.get("root").x < p.get("a").x);
  assert.equal(p.get("a").x, p.get("b").x);
  assert.ok(p.get("shared").x > p.get("b").x);
});
test("cycles and self references terminate without placing cards on top of each other", () => {
  const p = check(
    ["root", "a", "b", "tail"],
    [
      ["root", "a"],
      ["a", "b"],
      ["b", "a"],
      ["a", "a"],
      ["b", "tail"],
    ],
    [300, 800, 220, 500],
  );
  assert.equal(p.get("a").x, p.get("b").x);
  assert.ok(p.get("root").x < p.get("a").x);
  assert.ok(p.get("tail").x > p.get("a").x);
});
test("disconnected groups and standalone cards occupy separate regions", () => {
  check(
    ["a", "b", "c", "d", "alone"],
    [
      ["a", "b"],
      ["c", "d"],
    ],
    [1100, 100, 300, 800, 650],
  );
});
test("independent types use multiple columns rather than a single tall stack", () => {
  const ids = Array.from({ length: 12 }, (_, i) => String(i));
  const p = check(
    ids,
    [],
    ids.map(() => 300),
  );
  assert.ok(new Set([...p.values()].map((n) => n.x)).size > 1);
});
test("empty graphs are valid and layout refuses unknown geometry", () => {
  assert.deepEqual(layoutNodes([], [], new Map()), new Map());
  assert.throws(() => layoutNodes([{ type: "a" }], [], new Map()));
});
