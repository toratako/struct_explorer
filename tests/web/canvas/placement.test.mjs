import test from "node:test";
import assert from "node:assert/strict";
import {
  focusRect,
  placeNode,
  revealRect,
} from "../../../src/canvas/placement.ts";

const size = { width: 400, height: 300 };
const viewport = { x: 0, y: 0, width: 1100, height: 750 };

function separated(a, b) {
  return (
    a.x + a.width <= b.x ||
    b.x + b.width <= a.x ||
    a.y + a.height <= b.y ||
    b.y + b.height <= a.y
  );
}

test("a free position next to the source is kept", () => {
  const source = { x: 20, y: 60, width: 400, height: 500 };
  const preferred = { x: 500, y: 180 };
  assert.deepEqual(placeNode(size, [source], viewport, preferred), preferred);
});

test("available space on the left beats opening offscreen on the right", () => {
  const source = { x: 500, y: 50, width: 400, height: 550 };
  const position = placeNode(size, [source], viewport, { x: 980, y: 160 });
  assert.ok(position.x >= 0 && position.x + size.width < source.x);
  assert.ok(position.y >= 0 && position.y + size.height <= viewport.height);
});

test("measured tall obstacles and overlapping occupied ranges are respected", () => {
  const obstacles = [
    { x: 500, y: -800, width: 400, height: 2000 },
    { x: 510, y: -100, width: 400, height: 300 },
    { x: 10, y: -500, width: 400, height: 1600 },
  ];
  const before = structuredClone(obstacles);
  const position = placeNode(size, obstacles, viewport, { x: 500, y: 200 });
  assert.ok(Number.isFinite(position.x) && Number.isFinite(position.y));
  for (const obstacle of obstacles)
    assert.ok(separated({ ...position, ...size }, obstacle));
  assert.deepEqual(obstacles, before);
});

test("a gap between existing cards is filled before extending the column", () => {
  const obstacles = [
    { x: 100, y: -400, width: 400, height: 500 },
    { x: 100, y: 600, width: 400, height: 500 },
  ];
  const position = placeNode(size, obstacles, viewport, { x: 100, y: 200 });
  assert.deepEqual(position, { x: 100, y: 200 });
});

test("search can place the matching field in view even in a very tall card", () => {
  const focus = { x: 0, y: 2400, width: 400, height: 64 };
  const tall = { width: 400, height: 4000 };
  const position = placeNode(tall, [], viewport, { x: 350, y: 100 }, focus);
  assert.ok(position.y < 0);
  assert.ok(position.y + focus.y >= 0);
  assert.ok(position.y + focus.y + focus.height <= viewport.height);
});

test("dense canvases have a finite free position without changing other cards", () => {
  const obstacles = Array.from({ length: 100 }, (_, i) => ({
    x: (i % 10) * 430 - 1000,
    y: Math.floor(i / 10) * 420 - 1600,
    width: 400,
    height: 390,
  }));
  const position = placeNode(size, obstacles, viewport, { x: 300, y: 200 });
  for (const obstacle of obstacles)
    assert.ok(separated({ ...position, ...size }, obstacle));
  assert.deepEqual(
    placeNode(size, obstacles, viewport, { x: 300, y: 200 }),
    position,
  );
});

test("revealing a visible card preserves the view at any zoom", () => {
  for (const zoom of [0.15, 0.65, 1, 2]) {
    const view = { x: 20, y: 30, zoom };
    assert.deepEqual(
      revealRect(view, viewport, { x: 10, y: 20, ...size }),
      view,
    );
  }
});

test("offscreen cards move only to the nearest visible edge, keeping zoom", () => {
  const view = { x: -20, y: 40, zoom: 0.75 };
  const rect = { x: 1200, y: 900, ...size };
  const next = revealRect(view, viewport, rect);
  assert.deepEqual(next, { x: -100, y: -150, zoom: 0.75 });
  assert.deepEqual(revealRect(next, viewport, rect), next);
  assert.deepEqual(view, { x: -20, y: 40, zoom: 0.75 });
});

test("oversized cards show their heading in narrow or short viewports", () => {
  const narrow = { x: 12, y: 12, width: 260, height: 500 };
  const rect = { x: 800, y: -1500, width: 400, height: 4000 };
  const next = revealRect({ x: 0, y: 0, zoom: 1.5 }, narrow, rect);
  assert.equal(next.zoom, 1.5);
  assert.equal(next.x + rect.x * next.zoom, narrow.x);
  assert.equal(next.y + rect.y * next.zoom, narrow.y);
});

test("navigation centers an offscreen destination while preserving a usable zoom", () => {
  const rect = { x: 1800, y: -900, ...size };
  for (const zoom of [0.65, 0.8, 1, 1.5]) {
    const view = { x: -500, y: 100, zoom };
    const next = focusRect(view, viewport, rect);
    assert.equal(next.zoom, zoom);
    assert.equal(next.x + (rect.x + rect.width / 2) * zoom, viewport.width / 2);
    assert.equal(
      next.y + (rect.y + rect.height / 2) * zoom,
      viewport.height / 2,
    );
    assert.deepEqual(focusRect(next, viewport, rect), next);
    assert.deepEqual(view, { x: -500, y: 100, zoom });
  }
});

test("navigation recovers readable scale from an overview and fits narrow screens", () => {
  const view = { x: -4000, y: 2000, zoom: 0.15 };
  const rect = { x: 2000, y: -1000, ...size };
  assert.equal(focusRect(view, viewport, rect).zoom, 1);
  const narrow = { x: 12, y: 12, width: 280, height: 500 };
  for (const zoom of [view.zoom, 2]) {
    const next = focusRect({ ...view, zoom }, narrow, rect);
    assert.ok(next.zoom > view.zoom);
    assert.ok(rect.width * next.zoom <= narrow.width);
    assert.equal(next.x + rect.x * next.zoom, narrow.x);
  }
});

test("long types retain readable headings while a requested field is centered", () => {
  const view = { x: 0, y: 0, zoom: 0.2 };
  const tall = { x: 800, y: -1500, width: 400, height: 4000 };
  const next = focusRect(view, viewport, tall);
  assert.equal(next.zoom, 1);
  assert.equal(next.y + tall.y * next.zoom, viewport.y);
  const field = { ...tall, y: tall.y + 2400, height: 64 };
  const focused = focusRect(next, viewport, field);
  assert.equal(
    focused.y + (field.y + field.height / 2) * focused.zoom,
    viewport.height / 2,
  );
});
