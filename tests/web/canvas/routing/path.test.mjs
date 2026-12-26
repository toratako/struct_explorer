import test from "node:test";
import assert from "node:assert/strict";
import {
  createCongestionIndex,
  routeEdge,
  roundedPoints,
  intersects,
} from "../../../../src/canvas/routing/path.ts";

import {
  describePath,
  visiblePath,
} from "../../../../src/canvas/routing/svg.ts";

function check(start, end, cards, previous = [], lane = 0) {
  const route = routeEdge(start, end, cards, previous, lane);
  assert.ok(route.length >= 2, "a route exists");
  assert.equal(route[0].x, start.x);
  assert.equal(route[0].y, start.y);
  assert.equal(route.at(-1).x, end.x);
  assert.equal(route.at(-1).y, end.y);
  assert.ok((route[1].x - start.x) * start.side > 0, "leaves the source side");
  assert.ok((route.at(-2).x - end.x) * end.side > 0, "enters the target side");
  for (let i = 1; i < route.length; i++) {
    assert.ok(route[i - 1].x === route[i].x || route[i - 1].y === route[i].y);
    for (const card of cards)
      assert.equal(
        intersects(route[i - 1], route[i], card),
        false,
        `route enters ${card.id}`,
      );
  }
  assert.ok(!describePath(roundedPoints(route)).d.includes("NaN"));
  return route;
}
const a = { id: "a", x: 0, y: 0, width: 400, height: 500 };
const b = { id: "b", x: 800, y: 100, width: 400, height: 600 };
test("routes around unrelated cards rather than through their bodies", () => {
  check({ x: 400, y: 250, side: 1 }, { x: 800, y: 150, side: -1 }, [
    a,
    b,
    { id: "block", x: 490, y: -100, width: 220, height: 750 },
  ]);
});
test("leftward edges and self references leave and enter the correct sides", () => {
  check({ x: 800, y: 400, side: -1 }, { x: 400, y: 70, side: 1 }, [a, b]);
  const loop = check({ x: 400, y: 250, side: 1 }, { x: 0, y: 70, side: -1 }, [
    a,
  ]);
  assert.ok(loop.some((p) => p.y < 0 || p.y > 500));
});
test("multiple connections can use separate corridors around an obstacle", () => {
  const cards = [a, b, { id: "block", x: 490, y: 0, width: 220, height: 550 }];
  const first = check(
    { x: 400, y: 250, side: 1 },
    { x: 800, y: 150, side: -1 },
    cards,
  );
  const second = check(
    { x: 400, y: 320, side: 1 },
    { x: 800, y: 170, side: -1 },
    cards,
    [first],
    1,
  );
  const horizontal = (route) =>
    route.slice(1).flatMap((p, i) => (p.y === route[i].y ? [p.y] : []));
  assert.ok(horizontal(second).some((y) => !horizontal(first).includes(y)));
});
test("occluded ports never fall back to lines through an overlapping card", () => {
  const covered = { id: "cover", x: 350, y: 100, width: 300, height: 300 };
  assert.deepEqual(
    routeEdge({ x: 400, y: 250, side: 1 }, { x: 800, y: 150, side: -1 }, [
      a,
      b,
      covered,
    ]),
    [],
  );
});

test("narrow gaps still connect without a fixed-length stub entering the other card", () => {
  const near = { ...b, x: 410 };
  check({ x: 400, y: 250, side: 1 }, { x: 410, y: 150, side: -1 }, [a, near]);
});

test("routes out of an enclosure when the rows near both ports are blocked", () => {
  const path = check({ x: 0, y: 0, side: 1 }, { x: 1000, y: 0, side: -1 }, [
    { x: 400, y: -200, width: 200, height: 400 },
    { x: -100, y: -300, width: 1200, height: 200 },
    { x: -100, y: 100, width: 1200, height: 200 },
  ]);
  assert.ok(path.some((p) => Math.abs(p.y) >= 300));
});

test("long connections avoid intervening cards away from either port's row", () => {
  const cards = Array.from({ length: 12 }, (_, i) => ({
    x: 200 + (i % 3) * 300,
    y: -100 + Math.floor(i / 3) * 300 + (i % 3) * 40,
    width: 200,
    height: 180,
  }));
  const first = check(
    { x: 0, y: 0, side: 1 },
    { x: 1200, y: 1150, side: -1 },
    cards,
  );
  check(
    { x: 1200, y: 1120, side: -1 },
    { x: 0, y: 30, side: 1 },
    cards,
    [first],
    1,
  );
});

test("congestion counts every overlap and crossing among many lines sharing coordinates", () => {
  let seed = 71;
  const random = (limit) => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return Math.floor((seed / 2 ** 32) * limit);
  };
  // Few distinct coordinates give long runs of lines on the same row or column.
  const line = () => {
    const at = random(5) * 4,
      from = random(200),
      to = random(200);
    return random(2)
      ? [
          { x: from, y: at },
          { x: to, y: at },
        ]
      : [
          { x: at, y: from },
          { x: at, y: to },
        ];
  };
  const read = ([a, b]) => {
    const [along, across] = a.y === b.y ? ["x", "y"] : ["y", "x"];
    const ends = [a[along], b[along]];
    return {
      along,
      at: a[across],
      min: Math.min(...ends),
      max: Math.max(...ends),
    };
  };
  const lines = Array.from({ length: 1500 }, line);
  const index = createCongestionIndex(lines);
  for (let i = 0; i < 3000; i++) {
    if (i < 1500) {
      lines.push(line());
      index.add(lines.at(-1));
    }
    if (i % 10) continue;
    const [a, b] = line();
    const step = read([a, b]);
    let expected = 0;
    for (const other of lines.map(read)) {
      const overlap =
        Math.min(step.max, other.max) - Math.max(step.min, other.min);
      if (other.along !== step.along) {
        if (
          other.at > step.min &&
          other.at < step.max &&
          step.at > other.min &&
          step.at < other.max
        )
          expected += 45;
      } else if (Math.abs(step.at - other.at) < 5 && overlap > 0)
        expected += overlap * 4 + 40;
    }
    assert.equal(index.cost(a, b), expected);
  }
});

test("rounded bends do not cut inside a card whose border the route follows", () => {
  const { d } = describePath(
    roundedPoints(
      [
        { x: 0, y: 10 },
        { x: 10, y: 10 },
        { x: 10, y: 0 },
      ],
      [{ x: 0, y: 0, width: 10, height: 10 }],
    ),
  );
  assert.ok(d.includes("L10,10"));
  assert.ok(!d.includes("L5,10"));
});

test("a path with both ports offscreen keeps its visible runs and hit geometry separate", () => {
  const clip = { left: -10, top: -10, right: 10, bottom: 10 };
  const path = describePath(
    roundedPoints([
      { x: -100000, y: -4 },
      { x: 100000, y: -4 },
      { x: 100000, y: 4 },
      { x: -100000, y: 4 },
    ]),
  );
  // Rejoining the two runs would add a clickable segment with no connection.
  assert.equal(visiblePath(path, clip), "M-10,-4L10,-4M10,4L-10,4");
  assert.equal(visiblePath(path, { ...clip, top: 20, bottom: 40 }), "");
  assert.equal(visiblePath(path, path.bounds), path.d);
  const corner = describePath(
    roundedPoints([
      { x: 0, y: 10000 },
      { x: 0, y: 0 },
      { x: 10000, y: 0 },
    ]),
  );
  assert.equal(visiblePath(corner, clip), "M0,10L0,6Q0,0 6,0L10,0");
});

test("dense ranks with staggered gaps keep leftward and rightward routes clear", () => {
  const cards = Array.from({ length: 80 }, (_, i) => ({
    x: 200 + (i % 8) * 300,
    y: -100 + Math.floor(i / 8) * 200 + (i % 8) * 25,
    width: 235,
    height: 186,
  }));
  const a = { x: 0, y: 400, side: 1 },
    b = { x: 2800, y: 1000, side: -1 };
  const outward = check(a, b, cards);
  check(b, a, cards, [outward], 1);
  assert.ok(outward.every((p) => p.y >= 0 && p.y <= 1900));
});
