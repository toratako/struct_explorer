import test from "node:test";
import assert from "node:assert/strict";
import { createEdgeRouter } from "../../../../src/canvas/routing/router.ts";
import { intersects } from "../../../../src/canvas/routing/path.ts";

const cards = [
  { id: "a", x: 0, y: 0, width: 400, height: 500 },
  { id: "b", x: 900, y: 100, width: 400, height: 500 },
  { id: "c", x: 0, y: 2000, width: 400, height: 500 },
  { id: "d", x: 900, y: 2100, width: 400, height: 500 },
];
const connections = [
  {
    key: "ab",
    start: { x: 400, y: 250, side: 1 },
    end: { x: 900, y: 170, side: -1 },
  },
  {
    key: "cd",
    start: { x: 400, y: 2250, side: 1 },
    end: { x: 900, y: 2170, side: -1 },
  },
];

function clear(paths, cards) {
  for (const path of paths) {
    assert.ok(path.length >= 2);
    for (let i = 1; i < path.length; i++)
      for (const card of cards)
        assert.equal(intersects(path[i - 1], path[i], card), false);
  }
}

test("moving a connected card updates its route without moving distant routes", () => {
  const route = createEdgeRouter();
  const moved = structuredClone(cards),
    links = structuredClone(connections);
  const first = route(moved, links);
  moved[0].x += 40;
  links[0].start.x += 40;
  const next = route(moved, links);
  assert.deepEqual(next[1], first[1]);
  assert.deepEqual(next[0][0], links[0].start);
  clear(next, moved);
});

test("inserting, resizing and removing a blocker invalidates nearby routes", () => {
  const route = createEdgeRouter();
  const first = route(cards, connections);
  const block = { id: "block", x: 550, y: -100, width: 200, height: 900 };
  const blocked = route([...cards, block], connections);
  assert.notDeepEqual(blocked[0], first[0]);
  assert.deepEqual(blocked[1], first[1]);
  clear(blocked, [...cards, block]);
  block.y = -200;
  block.height = 1200;
  const resized = route([...cards, block], connections);
  clear(resized, [...cards, block]);
  const removed = route(cards, connections);
  assert.deepEqual(removed[1], first[1]);
  clear(removed, cards);
});

test("occluded ports disappear and recover when the covering card moves away", () => {
  const route = createEdgeRouter();
  route(cards, connections);
  const cover = { id: "cover", x: 350, y: 200, width: 200, height: 200 };
  assert.deepEqual(route([...cards, cover], connections)[0], []);
  cover.y = 1200;
  clear(route([...cards, cover], connections), [...cards, cover]);
});

test("shared target ports, direction and connection order cannot leave stale endpoints", () => {
  const route = createEdgeRouter();
  const links = structuredClone(connections);
  route(cards, links);
  links[0].end.y += 20;
  let paths = route(cards, links);
  assert.deepEqual(paths[0].at(-1), links[0].end);
  links[0].end = { x: 1300, y: 170, side: 1 };
  paths = route(cards, links);
  assert.deepEqual(paths[0].at(-1), links[0].end);
  clear(paths, cards);
  paths = route(cards, links.toReversed());
  assert.deepEqual(paths[0][0], links[1].start);
  assert.deepEqual(paths[1].at(-1), links[0].end);
  clear(paths, cards);
});

test("clearing and reopening connections restores valid paths", () => {
  const route = createEdgeRouter();
  const first = route(cards, connections);
  assert.deepEqual(route([], []), []);
  const next = route(cards, connections);
  assert.deepEqual(next, first);
  clear(next, cards);
});
