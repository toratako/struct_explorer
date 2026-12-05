import test from "node:test";
import assert from "node:assert/strict";
import { createFocusHistory } from "../../../src/canvas/history.ts";

const at = (type, x = 0, field = null) => ({
  focus: { type, field },
  selection: { type, field },
  view: { x, y: 40, zoom: 0.8 },
});

test("back/forward restores the field, destination and view actually left", () => {
  const history = createFocusHistory();
  const source = at("root", -80, "member");
  const target = { ...at("child", -700), selection: source.selection };
  history.record(source, target);
  source.view.x = 123;
  const panned = { ...target, view: { x: -500, y: 90, zoom: 1.2 } };
  assert.deepEqual(history.travel(-1, panned), at("root", -80, "member"));
  assert.deepEqual(history.travel(1, at("root")), panned);
  assert.equal(history.canForward, false);
});

test("new visits discard the forward branch, repeated visits preserve it", () => {
  const history = createFocusHistory();
  history.record(at("a"), at("b"));
  history.record(at("b"), at("c"));
  assert.deepEqual(history.travel(-1, at("c")), at("b"));
  history.record(at("b"), at("b"));
  assert.equal(history.canForward, true);
  history.record(at("b"), at("d"));
  assert.equal(history.canForward, false);
  assert.deepEqual(history.travel(-1, at("d")), at("b"));
  assert.deepEqual(history.travel(-1, at("b")), at("a"));
  assert.equal(history.travel(-1, at("a")), undefined);
});

test("removed destinations are skipped and resets clear both directions", () => {
  const history = createFocusHistory();
  history.record(at("a"), at("b"));
  history.record(at("b"), at("c"));
  history.prune((entry) => entry.focus.type !== "b");
  assert.deepEqual(history.travel(-1, at("c")), at("a"));
  history.reset();
  assert.equal(history.canBack, false);
  assert.equal(history.canForward, false);
});
