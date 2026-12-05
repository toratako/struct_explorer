import test from "node:test";
import assert from "node:assert/strict";
import { createSearchClient } from "../../../../src/catalog/search/client.ts";

function installWorker(t, mock) {
  const original = Object.getOwnPropertyDescriptor(globalThis, "Worker");
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "Worker", original);
    else delete globalThis.Worker;
  });
  globalThis.Worker = mock;
}

const header = (row) => ({ length: 1, first: [row], last: [] });
const page = (results, start = 0) =>
  new Promise((resolve) => results.read(start, resolve));

test("superseded, cleared and disposed queries cannot replace the current list", async (t) => {
  let worker;
  const requests = [];
  installWorker(
    t,
    class {
      constructor() {
        worker = this;
      }
      postMessage(request) {
        if (!Array.isArray(request)) requests.push(request.query);
      }
      terminate() {}
    },
  );

  const shown = [];
  const client = createSearchClient([], (rows) => shown.push(rows));
  client.search("first", false);
  client.search("intermediate", false);
  client.search("latest", false);
  worker.onmessage({ data: header("first") });
  assert.deepEqual(shown, []);
  assert.deepEqual(requests, ["first", "latest"]);
  worker.onmessage({ data: header("latest") });
  assert.deepEqual(await page(shown[0]), ["latest"]);

  client.search("cleared while running", false);
  client.search("", false);
  worker.onmessage({ data: header("cleared while running") });
  client.search("previous dataset", false);
  client.dispose();
  worker.onmessage({ data: header("previous dataset") });
  assert.equal(shown.length, 1);
});

const records = [
  {
    id: "record",
    name: "record_t",
    tag: "",
    aliases: [],
    anonymous: false,
    kind: "struct",
    fields: [{ id: "field", name: "answer" }],
  },
];

test("when workers cannot start, search opens the matching field using the local index", async (t) => {
  installWorker(
    t,
    class {
      constructor() {
        throw new Error("Worker disabled");
      }
    },
  );
  const ready = Promise.withResolvers();
  const client = createSearchClient(records, ready.resolve);
  client.search("=answer", false);
  const rows = await page(await ready.promise);
  assert.deepEqual(
    rows.map(({ record, field }) => [record.id, field.id]),
    [["record", "field"]],
  );
});

test("a worker error during a search retries the latest query and ignores a late worker response", async (t) => {
  const submitted = Promise.withResolvers();
  let worker;
  installWorker(
    t,
    class {
      constructor() {
        worker = this;
      }
      postMessage(request) {
        if (!Array.isArray(request)) submitted.resolve();
      }
      terminate() {}
    },
  );

  const completed = Promise.withResolvers();
  const shown = [];
  const client = createSearchClient(records, (rows) => {
    shown.push(rows);
    completed.resolve();
  });
  client.search("=record_t", false);
  await submitted.promise;
  client.search("=answer", false);
  worker.onerror({ preventDefault() {} });
  worker.onmessage({ data: [] });
  await completed.promise;
  assert.deepEqual(
    (await page(shown[0])).map(({ field }) => field?.id),
    ["field"],
  );
  assert.equal(shown.length, 1);
});

test("preparing search on focus can fail before a query without replacing the type list", async (t) => {
  let worker;
  installWorker(
    t,
    class {
      constructor() {
        worker = this;
      }
      postMessage() {}
      terminate() {}
    },
  );
  const completed = Promise.withResolvers();
  const shown = [];
  const client = createSearchClient(records, (rows) => {
    shown.push(rows);
    completed.resolve();
  });
  client.prepare();
  worker.onerror({ preventDefault() {} });
  assert.deepEqual(shown, []);
  client.search("=answer", false);
  await completed.promise;
  assert.deepEqual(
    (await page(shown[0])).map(({ field }) => field?.id),
    ["field"],
  );
});

test("a delayed result page cannot populate a newer search at the same position", async (t) => {
  let worker, last;
  installWorker(
    t,
    class {
      constructor() {
        worker = this;
      }
      postMessage(message) {
        last = message;
      }
      terminate() {}
    },
  );
  let shown;
  const client = createSearchClient([], (pages) => {
    shown = pages;
  });
  const response = { length: 400, first: ["head"], last: ["tail"] };
  client.search("old", false);
  worker.onmessage({ data: response });
  let oldPagePainted = false;
  shown.read(192, () => {
    oldPagePainted = true;
  });
  const old = last;
  client.search("current", false);
  worker.onmessage({ data: response });
  const middle = page(shown, 192);
  const current = last;
  worker.onmessage({ data: { ...old, rows: ["stale"] } });
  worker.onmessage({ data: { ...current, rows: ["current"] } });
  assert.deepEqual(await middle, ["current"]);
  assert.equal(oldPagePainted, false);
  assert.deepEqual(await page(shown, 384), ["tail"]);
  client.dispose();
});

test("worker loss fulfills pending pages locally without replacing the current list", async (t) => {
  let worker;
  const submitted = Promise.withResolvers();
  installWorker(
    t,
    class {
      constructor() {
        worker = this;
      }
      postMessage(message) {
        if (message?.query) submitted.resolve();
        if (message?.start !== undefined) throw new Error("worker stopped");
      }
      terminate() {}
    },
  );
  const all = Array.from({ length: 300 }, (_, i) => ({
    ...records[0],
    id: String(i),
    name: `owner_${i}`,
    fields: records[0].fields,
  }));
  const shown = [];
  const client = createSearchClient(all, (pages) => shown.push(pages));
  client.search("=answer", false);
  await submitted.promise;
  worker.onmessage({ data: { length: all.length, first: [], last: [] } });
  const pending = page(shown[0], 96);
  const duringRecovery = page(shown[0], 192);
  const restored = await pending;
  assert.equal(restored[0].record.name, "owner_96");
  assert.equal(restored[0].field.id, "field");
  assert.equal((await duringRecovery)[0].record.name, "owner_192");
  assert.equal(shown.length, 1);
  client.dispose();
});
