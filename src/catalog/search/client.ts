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

export function createSearchClient(
  records: SearchRecord[],
  show: (results: SearchPages | undefined) => void,
) {
  let worker: Worker | undefined;
  let active: SearchRequest | undefined;
  let latest: SearchRequest | undefined;
  let displayed: SearchRequest | undefined;
  let recoveredPages: SearchPages | undefined;
  let generation = 0;
  const pending = new Map<number, (rows: SearchResult[]) => void>();
  let initializing = false;
  let disposed = false;
  let useLocal = false;
  let local:
    ReturnType<typeof import("./engine.ts").createTypeSearch> | undefined;

  function finish(results: SearchPages | undefined) {
    const completed = active;
    active = undefined;
    if (disposed) return;
    if (completed && latest === completed) {
      latest = undefined;
      if (completed === displayed && results) {
        // Keep the mounted pages and the user's pending Tab or scroll position.
        // Fallback only replaces the backing store for the remaining pages.
        recoveredPages = results;
        for (const [start, accept] of pending) results.read(start, accept);
        pending.clear();
        return;
      }
      pending.clear();
      displayed = results && completed;
      show(results);
    } else dispatch();
  }

  async function fallback(request: SearchRequest) {
    try {
      if (!local) {
        const { createTypeSearch } = await import("./engine.ts");
        if (disposed) return;
        local = createTypeSearch(records);
      }
      if (latest !== request) finish(undefined);
      else {
        const rows = local(request.query, request.anonymous);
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
    worker?.terminate();
    worker = undefined;
    latest ??= displayed;
    useLocal = true;
    active = undefined;
    initializing = false;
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
          if (worker !== created) return;
          sliceStart = performance.now();
        }
      }
      if (!latest) created.postMessage("prepare");
    } catch {
      if (worker === created) workerFailed();
      return;
    }
    if (worker === created) {
      initializing = false;
      dispatch();
    }
  }

  function prepare() {
    if (disposed || worker || useLocal) return;
    try {
      const created = new Worker(new URL("./worker.ts", import.meta.url), {
        type: "module",
      });
      worker = created;
      created.onmessage = ({ data }: MessageEvent<SearchReply>) => {
        if (worker !== created) return;
        if ("start" in data) {
          if (data.generation !== displayed?.generation) return;
          const accept = pending.get(data.start);
          pending.delete(data.start);
          accept?.(data.rows);
          return;
        }
        const request = active;
        finish({
          length: data.length,
          read(start, accept) {
            if (!request || request !== displayed) return;
            if (recoveredPages) recoveredPages.read(start, accept);
            else if (start === 0) accept(data.first);
            else if (start + SEARCH_PAGE_SIZE >= data.length) accept(data.last);
            else {
              pending.set(start, accept);
              if (worker !== created) return; // Await the in-flight local recovery.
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
        if (worker === created) workerFailed();
      };
      created.onmessageerror = () => {
        if (worker === created) workerFailed();
      };
      initializing = true;
      void initialize(created);
    } catch {
      workerFailed();
    }
  }

  function dispatch() {
    if (disposed || initializing || active || !latest) return;
    if (!useLocal && !worker) {
      prepare();
      return;
    }
    try {
      active = latest;
      if (worker) worker.postMessage(active);
      else void fallback(active);
    } catch {
      workerFailed();
    }
  }

  return {
    prepare,
    search(query: string, anonymous: boolean) {
      displayed = undefined;
      recoveredPages = undefined;
      pending.clear();
      latest = query
        ? { query, anonymous, generation: ++generation }
        : undefined;
      if (!query) worker?.postMessage("clear");
      dispatch();
    },
    dispose() {
      disposed = true;
      displayed = undefined;
      recoveredPages = undefined;
      pending.clear();
      worker?.terminate();
      worker = undefined;
    },
  };
}
