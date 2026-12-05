import test from "node:test";
import assert from "node:assert/strict";
import { createLayoutClient } from "../../../../src/canvas/layout/client.ts";

const input = (id) => ({
  method: "network-simplex",
  nodes: [{ id, width: 400, height: 300 }],
  edges: [],
  aspectRatio: 1,
});
const tick = () => new Promise((resolve) => setTimeout(resolve, 5));

function setup() {
  const workers = [];
  const client = createLayoutClient(() => {
    const worker = {
      jobs: [],
      terminated: false,
      postMessage(message) {
        if (message.cmd === "register")
          this.onmessage({ data: { id: message.id, data: true } });
        else this.jobs.push(message);
      },
      finish(index = 0) {
        const { id, graph } = this.jobs[index];
        this.onmessage({
          data: {
            id,
            data: {
              ...graph,
              children: graph.children.map((n) => ({ ...n, x: 40, y: 80 })),
            },
          },
        });
      },
      terminate() {
        this.terminated = true;
      },
    };
    workers.push(worker);
    return worker;
  });
  return { client, workers };
}

test("the worker is lazy and rapid requests compute only the active and latest graphs", async () => {
  const { client, workers } = setup();
  assert.equal(workers.length, 0);
  const first = client.layout(input("first"));
  const second = client.layout(input("skipped"));
  const skipped = assert.rejects(second, { name: "AbortError" });
  const third = client.layout(input("latest"));
  await skipped;
  assert.equal(workers[0].jobs.length, 1);
  workers[0].finish();
  assert.deepEqual(await first, new Map([["first", { x: 40, y: 80 }]]));
  await tick();
  assert.equal(workers[0].jobs.length, 2);
  assert.equal(workers[0].jobs[1].graph.children[0].id, "latest");
  workers[0].finish(1);
  assert.deepEqual(await third, new Map([["latest", { x: 40, y: 80 }]]));
  client.cancel();
});

test("cancellation rejects active and queued work and ignores late messages and errors", async () => {
  const { client, workers } = setup();
  const first = assert.rejects(client.layout(input("old")), {
    name: "AbortError",
  });
  const queued = assert.rejects(client.layout(input("queued")), {
    name: "AbortError",
  });
  client.cancel();
  await Promise.all([first, queued]);
  assert.equal(workers[0].terminated, true);
  const fresh = client.layout(input("new"));
  workers[0].finish();
  workers[0].onerror({ message: "late error", preventDefault() {} });
  await tick();
  assert.equal(workers[1].terminated, false);
  workers[1].finish();
  assert.ok((await fresh).has("new"));
  client.cancel();
});

test("a failed worker releases pending requests and can be recreated for a retry", async () => {
  const { client, workers } = setup();
  const failed = assert.rejects(client.layout(input("failed")), /load failed/);
  workers[0].onerror({ message: "load failed", preventDefault() {} });
  await failed;
  const retry = client.layout(input("retry"));
  workers[1].finish();
  assert.ok((await retry).has("retry"));
  client.cancel();
});

test("an unresponsive worker times out without leaving the next request blocked", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { client, workers } = setup();
  const failed = assert.rejects(client.layout(input("stuck")), /timed out/);
  t.mock.timers.runAll();
  await failed;
  assert.equal(workers[0].terminated, true);
  t.mock.timers.reset();
  const retry = client.layout(input("retry"));
  workers[1].finish();
  assert.ok((await retry).has("retry"));
  client.cancel();
});
