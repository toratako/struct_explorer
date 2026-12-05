import test from "node:test";
import assert from "node:assert/strict";
import { createWorkspaceStorage } from "../../../src/workspace/storage.ts";
import { createState } from "../../../src/workspace/graph.ts";

const dataset = { meta: { id: "test", commit: "123" }, records: [] };
const key = "struct-explorer-v1:test:123";

function setup() {
  const values = new Map();
  const writes = [];
  const statuses = [];
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => {
      values.set(key, value);
      writes.push(key);
    },
  };
  let current = { data: dataset, state: createState(dataset) };
  const persistence = createWorkspaceStorage({
    getSnapshot: () => current,
    onStatus: (status) => statuses.push(status),
    getStorage: () => storage,
  });
  return {
    values,
    writes,
    statuses,
    storage,
    persistence,
    get current() {
      return current;
    },
    switchTo(next) {
      current = next;
    },
  };
}

test("pending saves coalesce and serialize the latest workspace", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fixture = setup();
  fixture.persistence.save();
  fixture.current.state.view.x = 42;
  fixture.persistence.save();
  assert.deepEqual(fixture.writes, []);
  t.mock.timers.runAll();
  assert.deepEqual(fixture.writes, [key]);
  assert.equal(JSON.parse(fixture.values.get(key)).view.x, 42);
});

test("flushing before a dataset switch cancels the pending save", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fixture = setup();
  fixture.persistence.save();
  fixture.persistence.flush();
  const next = { meta: { id: "next", commit: "456" }, records: [] };
  fixture.switchTo({ data: next, state: createState(next) });
  t.mock.timers.runAll();
  assert.deepEqual(fixture.writes, [key]);
  fixture.persistence.flush();
  assert.deepEqual(fixture.writes, [key, "struct-explorer-v1:next:456"]);
});

test("restoration retains valid state if remembering the dataset fails", () => {
  const fixture = setup();
  const saved = createState(dataset);
  saved.view = { x: 80, y: -20, zoom: 0.5 };
  fixture.values.set(key, JSON.stringify(saved));
  fixture.storage.setItem = () => {
    throw new Error("read only");
  };
  const result = fixture.persistence.restore(dataset);
  assert.deepEqual(result, { state: saved, restored: true, failed: true });
  fixture.persistence.flush();
  assert.deepEqual(fixture.statuses, ["Could not save"]);
});

test("missing, incompatible and inaccessible storage keep the default workspace", () => {
  const fixture = setup();
  assert.deepEqual(fixture.persistence.restore(dataset), {
    state: createState(dataset),
    restored: false,
    failed: false,
  });
  assert.equal(fixture.persistence.preferredDataset(), "test");
  const aliased = fixture.persistence.restore(dataset, "manifest-entry");
  assert.equal(aliased.state.dataset, "test");
  assert.equal(fixture.persistence.preferredDataset(), "manifest-entry");
  fixture.values.set(
    key,
    JSON.stringify({ ...createState(dataset), commit: "other" }),
  );
  fixture.values.delete("struct-explorer-dataset");
  assert.deepEqual(fixture.persistence.restore(dataset), {
    state: createState(dataset),
    restored: false,
    failed: true,
  });
  assert.equal(fixture.persistence.preferredDataset(), null);
  const inaccessible = createWorkspaceStorage({
    getSnapshot: () => fixture.current,
    onStatus: (status) => fixture.statuses.push(status),
    getStorage: () => {
      throw new Error("storage unavailable");
    },
  });
  assert.deepEqual(inaccessible.restore(dataset), {
    state: createState(dataset),
    restored: false,
    failed: true,
  });
  assert.equal(inaccessible.preferredDataset(), null);
  inaccessible.flush();
  assert.deepEqual(fixture.statuses, ["Could not save"]);
});

test("flushing before a workspace exists only cancels the pending timer", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fixture = setup();
  fixture.switchTo(undefined);
  fixture.persistence.save();
  fixture.persistence.flush();
  t.mock.timers.runAll();
  assert.deepEqual(fixture.writes, []);
  assert.deepEqual(fixture.statuses, ["Saving"]);
});

test("restores the current workspace and remembers its dataset", () => {
  const fixture = setup();
  const saved = createState(dataset);
  saved.view = { x: 120, y: -60, zoom: 0.75 };
  fixture.values.set(key, JSON.stringify(saved));
  assert.deepEqual(fixture.persistence.restore(dataset), {
    state: saved,
    restored: true,
    failed: false,
  });
  assert.deepEqual(JSON.parse(fixture.values.get(key)), saved);
  assert.equal(fixture.persistence.preferredDataset(), "test");
  assert.deepEqual(fixture.writes, ["struct-explorer-dataset"]);
});

test("invalid saved data is left untouched when restoration fails", () => {
  const fixture = setup();
  fixture.values.set(key, '{"schemaVersion":1}');
  assert.deepEqual(fixture.persistence.restore(dataset), {
    state: createState(dataset),
    restored: false,
    failed: true,
  });
  assert.equal(fixture.values.get(key), '{"schemaVersion":1}');
  assert.deepEqual(fixture.writes, []);
});
