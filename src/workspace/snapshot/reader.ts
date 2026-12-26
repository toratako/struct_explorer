import SnapshotWorker from "./worker.ts?worker&inline";
import type { SnapshotMessage } from "./worker.ts";
import { getJSON } from "../json.ts";
import { createSnapshotAssembler } from "./assembler.ts";

export function readSnapshot<T>(url: string, signal: AbortSignal): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    signal.throwIfAborted();
    const worker = new SnapshotWorker();
    const assembler = createSnapshotAssembler();
    function settle(result: () => T | Promise<T>) {
      signal.removeEventListener("abort", abort);
      worker.terminate();
      try {
        resolve(result());
      } catch (error) {
        reject(error);
      }
    }
    const fail = (error: unknown) =>
      settle(() => {
        throw error;
      });
    const abort = () => fail(signal.reason);
    signal.addEventListener("abort", abort, { once: true });
    worker.onmessage = ({ data }: MessageEvent<SnapshotMessage>) => {
      if (data === "done") settle(() => assembler.finish() as T);
      else if ("error" in data) fail(new Error(data.error));
      else
        try {
          assembler.push(data);
        } catch (error) {
          fail(error);
        }
    };
    worker.onerror = (event) => {
      event.preventDefault();
      settle(() => getJSON<T>(url, signal));
    };
    worker.postMessage(url);
  });
}
