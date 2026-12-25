import { yieldToInput } from "../../ui/scheduling.ts";
import type { SearchRecord, SearchResult } from "./engine.ts";
import type { RecordBatch, SearchRequest } from "./worker.ts";
import {
  SEARCH_PAGE_SIZE,
  type SearchPages,
  type SearchReply,
} from "./pages.ts";

// Only searchable metadata crosses the worker boundary. Bound the synchronous
// projection and structured clone even for a single very large declaration.
function* batches(records: SearchRecord[]) {
  const size = 2048;
  let batch: RecordBatch = [];
  let weight = 0;
  for (const { id, kind, name, tag, aliases, anonymous, fields } of records) {
    for (let i = 0; i === 0 || i < fields.length; i += size) {
      const end = Math.min(fields.length, i + size);
      const part: string[] = [];
      for (let j = i; j < end; j++) part.push(fields[j].id, fields[j].name);
      batch.push({ id, kind, name, tag, aliases, anonymous, fields: part });
      weight += 1 + end - i;
      if (weight >= size) {
        yield batch;
        batch = [];
        weight = 0;
      }
    }
  }
  if (batch.length) yield batch;
}

type Engine =
  | { kind: "idle" }
  | { kind: "loading"; worker: Worker }
  | { kind: "worker"; worker: Worker }
  | {
      kind: "local";
      search?: ReturnType<typeof import("./engine.ts").createTypeSearch>;
    }
  | { kind: "disposed" };

interface Displayed {
  request: SearchRequest;
  pending: Map<number, (rows: SearchResult[]) => void>;
  recovered?: SearchPages;
}

export function createSearchClient(
  records: SearchRecord[],
  show: (results: SearchPages | undefined) => void,
) {
  let engine: Engine = { kind: "idle" };
  let active: SearchRequest | undefined;
  let latest: SearchRequest | undefined;
  let displayed: Displayed | undefined;
  let generation = 0;

  const currentWorker = () => ("worker" in engine ? engine.worker : undefined);

  function finish(results: SearchPages | undefined) {
    const completed = active;
    active = undefined;
    if (engine.kind === "disposed") return;
    if (completed && latest === completed) {
      latest = undefined;
      if (completed === displayed?.request && results) {
        // Keep the mounted pages and the user's pending Tab or scroll position.
        // Fallback only replaces the backing store for the remaining pages.
        displayed.recovered = results;
        for (const [start, accept] of displayed.pending)
          results.read(start, accept);
        displayed.pending.clear();
        return;
      }
      displayed = results && { request: completed, pending: new Map() };
      show(results);
    } else dispatch();
  }

  async function searchLocally(
    local: Extract<Engine, { kind: "local" }>,
    request: SearchRequest,
  ) {
    try {
      if (!local.search) {
        const { createTypeSearch } = await import("./engine.ts");
        if (engine !== local) return;
        local.search = createTypeSearch(records);
      }
      if (latest !== request) finish(undefined);
      else {
        const rows = local.search(request.query, request.anonymous);
        finish({
          length: rows.length,
          read: (start, accept) =>
            accept(rows.slice(start, start + SEARCH_PAGE_SIZE)),
        });
      }
    } catch {
      finish(undefined);
    }
  }

  function workerFailed() {
    currentWorker()?.terminate();
    engine = { kind: "local" };
    latest ??= displayed?.request;
    active = undefined;
    dispatch();
  }

  async function initialize(created: Worker) {
    try {
      let sliceStart = performance.now();
      for (const batch of batches(records)) {
        created.postMessage(batch);
        // Batch size bounds each clone. Yield by elapsed time rather than
        // waiting one timer per batch on machines that can copy several.
        if (performance.now() - sliceStart >= 4) {
          await yieldToInput();
          if (currentWorker() !== created) return;
          sliceStart = performance.now();
        }
      }
      if (!latest) created.postMessage("prepare");
    } catch {
      if (currentWorker() === created) workerFailed();
      return;
    }
    if (currentWorker() === created) {
      engine = { kind: "worker", worker: created };
      dispatch();
    }
  }

  function prepare() {
    if (engine.kind !== "idle") return;
    try {
      const created = new Worker(new URL("./worker.ts", import.meta.url), {
        type: "module",
      });
      engine = { kind: "loading", worker: created };
      created.onmessage = ({ data }: MessageEvent<SearchReply>) => {
        if (currentWorker() !== created) return;
        if ("start" in data) {
          if (data.generation !== displayed?.request.generation) return;
          const accept = displayed.pending.get(data.start);
          displayed.pending.delete(data.start);
          accept?.(data.rows);
          return;
        }
        const request = active;
        finish({
          length: data.length,
          read(start, accept) {
            if (!displayed || request !== displayed.request) return;
            if (displayed.recovered) displayed.recovered.read(start, accept);
            else if (start === 0) accept(data.first);
            else if (start + SEARCH_PAGE_SIZE >= data.length) accept(data.last);
            else {
              displayed.pending.set(start, accept);
              if (currentWorker() !== created) return; // Await the in-flight local recovery.
              try {
                created.postMessage({ generation: request.generation, start });
              } catch {
                workerFailed();
              }
            }
          },
        });
      };
      created.onerror = (event) => {
        event.preventDefault();
        if (currentWorker() === created) workerFailed();
      };
      created.onmessageerror = () => {
        if (currentWorker() === created) workerFailed();
      };
      void initialize(created);
    } catch {
      workerFailed();
    }
  }

  function dispatch() {
    if (active || !latest) return;
    switch (engine.kind) {
      case "idle":
        prepare();
        return;
      case "worker":
        active = latest;
        try {
          engine.worker.postMessage(active);
        } catch {
          workerFailed();
        }
        return;
      case "local":
        active = latest;
        void searchLocally(engine, active);
        return;
      case "loading":
      case "disposed":
        return;
      default:
        engine satisfies never;
    }
  }

  return {
    prepare,
    search(query: string, anonymous: boolean) {
      displayed = undefined;
      latest = query
        ? { query, anonymous, generation: ++generation }
        : undefined;
      if (!query) currentWorker()?.postMessage("clear");
      dispatch();
    },
    dispose() {
      displayed = undefined;
      currentWorker()?.terminate();
      engine = { kind: "disposed" };
    },
  };
}
