import test from "node:test";
import assert from "node:assert/strict";
import { createRoutingScene } from "../../../../src/canvas/routing/scene.ts";

test("dragging a source redistributes ports on both sides of its shared target", () => {
  const state = {
    nodes: [
      { type: "a", x: 0, y: 0 },
      { type: "b", x: 0, y: 200 },
      { type: "target", x: 800, y: 0 },
    ],
    edges: [
      { from: "a", to: "target", field: "field1" },
      { from: "b", to: "target", field: "field2" },
      { from: "target", to: "target", field: "self" },
    ],
  };
  const graph = createRoutingScene(state, {
    height: () => 150,
    headerHeight: () => 90,
    fieldCenter: () => 80,
  });
  const [a, b, self] = graph.scene.connections;
  assert.ok(a.end.y < b.end.y);
  const before = { ...self.end };
  const reordered = graph.move({ type: "a", x: 0, y: 400 });
  assert.ok(b.end.y < a.end.y);
  assert.deepEqual([...reordered.links].sort(), [0, 1]);
  const crossed = graph.move({ type: "a", x: 1400, y: 400 });
  assert.deepEqual([a.end.side, b.end.side, self.end.side], [1, -1, 1]);
  assert.ok(self.end.y < a.end.y);
  assert.notEqual(self.end.y, before.y);
  assert.deepEqual([...crossed.links].sort(), [0, 1, 2]);
});
