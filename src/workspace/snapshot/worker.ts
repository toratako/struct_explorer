import { openJSON } from "../json.ts";

export type SnapshotMessage = Uint8Array | "done" | { error: string };

const send = (message: SnapshotMessage, transfer: Transferable[] = []) =>
  self.postMessage(message, { transfer });

// Decompressing a large snapshot takes about as long as parsing it. Do it here
// while the page parses the bytes that have already arrived.
self.onmessage = async ({ data: url }: MessageEvent<string>) => {
  try {
    const reader = (await openJSON(url)).body!.getReader();
    let chunks: Uint8Array[] = [],
      size = 0;
    function flush() {
      const bytes = new Uint8Array(size);
      let offset = 0;
      for (const chunk of chunks) {
        bytes.set(chunk, offset);
        offset += chunk.length;
      }
      chunks = [];
      size = 0;
      send(bytes, [bytes.buffer]);
    }
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      size += value.length;
      if (size >= 1 << 20) flush();
    }
    flush();
    send("done");
  } catch (error) {
    send({ error: error instanceof Error ? error.message : String(error) });
  }
};
