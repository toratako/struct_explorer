import test from "node:test";
import assert from "node:assert/strict";
import { createRoutingClient } from "../../../../src/canvas/routing/client.ts";

const scene = (x) => ({
  cards: [],
  connections: Array.from({ length: 200 }, (_, i) => ({
    key: String(i),
    target: "target",
    start: { x, y: i * 20, side: 1 },
    end: { x: x + 200, y: i * 20, side: -1 },
  })),
});

test("late routes cannot replace a newer geometry or resurrect a cleared workspace", () => {
  const sent = [];
  const worker = {
    postMessage(input) {
      sent.push(input);
    },
    terminate() {},
  };
  const client = createRoutingClient(() => worker);
  const painted = [];
  const request = (input) =>
    client.request(
      input,
      (paths) => painted.push(paths),
      () => {},
    );
  request(scene(0));
  request(scene(10));
  request(scene(20));
  worker.onmessage({ data: ["old"] });
  assert.equal(sent.at(-1).connections[0].start.x, 20);
  assert.deepEqual(painted, []);
  worker.onmessage({ data: ["latest"] });
  assert.deepEqual(painted, [["latest"]]);

  request(scene(30));
  request({ cards: [], connections: [] });
  worker.onmessage({ data: ["removed"] });
  assert.deepEqual(painted, [["latest"], []]);
});

test("when the routing worker fails, the latest scene still receives real paths", () => {
  const worker = { postMessage() {}, terminate() {} };
  const client = createRoutingClient(() => worker);
  let paths;
  for (const x of [0, 40])
    client.request(
      scene(x),
      (result) => {
        paths = result;
      },
      () => {},
    );
  worker.onerror({ preventDefault() {} });
  assert.equal(paths.length, 200);
  assert.equal(paths[0].d, "M40,0 L240,0");
  worker.onmessage({ data: [] });
  assert.equal(paths.length, 200);
});

test("successive drags retain skipped worker changes and publish only the latest paths", () => {
  const sent = [];
  const worker = {
    postMessage: (message) => sent.push(structuredClone(message)),
    terminate() {},
  };
  const client = createRoutingClient(() => worker);
  const graph = scene(0);
  graph.cards.push({ id: "a", x: 0, y: 0 }, { id: "b", x: 20, y: 0 });
  const painted = [];
  const paint = (paths, changes) =>
    painted.push({ paths: [...paths], changes });
  client.request(graph, paint, () => {});
  worker.onmessage({ data: ["A", "B", "C"] });

  function move(card, link) {
    graph.cards[card].y += 10;
    graph.connections[link].start.y = graph.cards[card].y;
    client.move(graph, { card, links: new Set([link]) }, paint, () => {});
  }
  move(0, 0);
  move(1, 1);
  move(0, 2);
  worker.onmessage({ data: { updates: [[0, "moved A"]] } });
  // The skipped intermediate request changed B. The worker must see B as
  // well as the latest A position before it can return the final geometry.
  assert.deepEqual(
    sent.at(-1).cardUpdates.map(([, card]) => [card.id, card.y]),
    [
      ["b", 10],
      ["a", 20],
    ],
  );
  assert.deepEqual(
    sent.at(-1).linkUpdates.map(([index]) => index),
    [1, 2],
  );
  assert.equal(painted.length, 1);
  worker.onmessage({ data: { updates: [[2, "moved C"]] } });
  assert.deepEqual(painted.at(-1), {
    paths: ["moved A", "B", "moved C"],
    changes: [0, 2],
  });
});
