import ELK from "elkjs/lib/elk-api.js";
import { createElkGraph, readElkPositions, type LayoutInput } from "./elk.ts";
import type { Point } from "../../types.ts";

interface PendingLayout {
  input: LayoutInput;
  resolve: (positions: Map<string, Point>) => void;
  reject: (error: Error) => void;
}

// ELK's small API stays on the UI thread; its native computation worker is
// downloaded only when needed. Keep only the latest queued layout request.
export function createLayoutClient(createWorker: () => Worker) {
  let worker: Worker | undefined;
  let engine: InstanceType<typeof ELK> | undefined;
  let active: PendingLayout | undefined, queued: PendingLayout | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function stop(error: Error) {
    clearTimeout(timer);
    worker?.terminate();
    worker = undefined;
    engine = undefined;
    active?.reject(error);
    queued?.reject(error);
    active = queued = undefined;
  }

  function dispatch() {
    if (active || !queued) return;
    const job = (active = queued);
    queued = undefined;
    try {
      if (!worker) {
        const created = createWorker();
        worker = created;
        created.onerror = (event) => {
          event.preventDefault();
          if (worker !== created) return;
          stop(new Error(event.message || "Failed to load layout engine"));
        };
        created.onmessageerror = () => {
          if (worker === created)
            stop(new Error("Could not receive layout results"));
        };
        engine = new ELK({
          algorithms: ["layered"],
          workerFactory: () => created,
        });
      }
      timer = setTimeout(
        () => stop(new Error("Layout calculation timed out")),
        20000,
      );
      engine!
        .layout(createElkGraph(job.input))
        .then((graph) => {
          if (active === job)
            job.resolve(readElkPositions(graph, job.input.nodes));
        })
        .catch((error: unknown) => {
          if (active === job)
            job.reject(
              error instanceof Error ? error : new Error(String(error)),
            );
        })
        .finally(() => {
          if (active !== job) return;
          clearTimeout(timer);
          active = undefined;
          dispatch();
        });
    } catch (error) {
      stop(error instanceof Error ? error : new Error(String(error)));
    }
  }

  return {
    layout(input: LayoutInput) {
      return new Promise<Map<string, Point>>((resolve, reject) => {
        queued?.reject(new DOMException("Superseded layout", "AbortError"));
        queued = { input, resolve, reject };
        dispatch();
      });
    },
    cancel() {
      stop(new DOMException("Cancelled layout", "AbortError"));
    },
  };
}
