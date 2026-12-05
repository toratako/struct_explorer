import test from "node:test";
import assert from "node:assert/strict";
import { loadSnapshot } from "../../../src/workspace/dataset.ts";

test("datasets without a viewer index load the canonical snapshot", async () => {
  const url = new URL("https://example.com/versions/one/index.json.gz");
  const requests = [];
  const canonical = { records: [], references: {} };
  const read = async (path) => {
    requests.push(path);
    return canonical;
  };
  assert.equal(
    await loadSnapshot(
      { id: "example" },
      url,
      read,
      new AbortController().signal,
    ),
    canonical,
  );
  assert.deepEqual(requests, [url.href]);
});

test("viewer request failures propagate without requesting another snapshot", async () => {
  const requests = [];
  const url = new URL("https://example.com/data/index.json.gz");
  await assert.rejects(
    loadSnapshot(
      { id: "example", viewerIndex: "viewer.json.gz" },
      url,
      async (path) => {
        requests.push(path);
        throw new Error("not found");
      },
      new AbortController().signal,
    ),
    /not found/,
  );
  assert.deepEqual(requests, [new URL("viewer.json.gz", url).href]);
});

test("switching datasets during a viewer request rejects the completed response", async () => {
  const controller = new AbortController();
  const requests = [];
  const url = new URL("https://example.com/data/index.json.gz");
  const read = async (path) => {
    requests.push(path);
    controller.abort();
    return {};
  };
  await assert.rejects(
    loadSnapshot(
      { id: "example", viewerIndex: "viewer.json.gz" },
      url,
      read,
      controller.signal,
    ),
    { name: "AbortError" },
  );
  assert.deepEqual(requests, [new URL("viewer.json.gz", url).href]);
});

test("viewer indexes are decoded and malformed or mismatched indexes are rejected", async () => {
  const url = new URL("https://example.com/data/index.json.gz");
  const packed = {
    meta: { id: "example" },
    viewerEncoding: {
      version: 1,
      strings: [],
      shapes: [[[["id", "string"]], {}]],
    },
    records: [[0, "type"]],
    references: {},
  };
  const entry = { id: "example", viewerIndex: "viewer.json.gz" };
  const signal = new AbortController().signal;
  assert.deepEqual(
    await loadSnapshot(entry, url, async () => structuredClone(packed), signal),
    { meta: packed.meta, records: [{ id: "type" }], references: {} },
  );
  for (const invalid of [
    { ...packed, records: [[0, 2]] },
    { ...packed, records: {} },
    { ...packed, references: { field: {} } },
    { ...packed, meta: { id: "other" } },
    {
      ...packed,
      viewerEncoding: {
        ...packed.viewerEncoding,
        shapes: [[[["fields", "rows"]], {}]],
      },
      records: [[0, {}]],
    },
  ]) {
    await assert.rejects(
      loadSnapshot(entry, url, async () => structuredClone(invalid), signal),
    );
  }
});
