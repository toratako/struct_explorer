import test from "node:test";
import assert from "node:assert/strict";
import { createObstacleIndex } from "../../../../src/canvas/routing/obstacles.ts";
import { inside, intersects } from "../../../../src/canvas/routing/path.ts";

test("indexed obstacles preserve scan results at borders, overlaps and narrow gaps", () => {
  let seed = 71;
  const random = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 2 ** 32;
  };
  const cards = Array.from({ length: 80 }, () => ({
    x: random() * 2000 - 1000,
    y: random() * 2000 - 1000,
    width: 10 + random() * 400,
    height: 10 + random() * 800,
  }));
  cards.push(
    { x: 2000, y: 2000, width: 400, height: 500 },
    { x: 2400.025, y: 2000, width: 400, height: 500 },
  );
  const index = createObstacleIndex(cards);
  for (const card of cards) {
    for (const delta of [-0.011, -0.01, 0, 0.01, 0.011, 0.5]) {
      for (const x of [card.x + delta, card.x + card.width + delta]) {
        for (const y of [card.y + delta, card.y + card.height + delta]) {
          const a = { x, y };
          assert.equal(
            index.inside(a),
            cards.some((r) => inside(a, r)),
          );
          for (const b of [
            { x: x + 1500, y },
            { x, y: y - 1500 },
            { x, y },
          ]) {
            const expected = cards.some((r) => intersects(a, b, r));
            assert.equal(index.intersects(a, b), expected);
            assert.equal(index.intersects(b, a), expected);
          }
        }
      }
    }
  }
});

test("open interval boundaries and empty scenes remain traversable", () => {
  const index = createObstacleIndex([
    { x: 0, y: 0, width: 10, height: 10 },
    { x: 0, y: 10, width: 10, height: 10 },
  ]);
  assert.equal(index.inside({ x: 5, y: 10 }), false);
  assert.equal(index.intersects({ x: 1, y: 10 }, { x: 9, y: 10 }), false);
  assert.equal(index.intersects({ x: 5, y: 1 }, { x: 5, y: 19 }), true);
  const empty = createObstacleIndex([]);
  assert.equal(empty.inside({ x: 0, y: 0 }), false);
  assert.equal(empty.intersects({ x: 0, y: 0 }, { x: 100, y: 0 }), false);
});
