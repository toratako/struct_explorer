async function isGzip(stream: ReadableStream<Uint8Array>) {
  const reader = stream.getReader();
  const prefix: number[] = [];
  try {
    while (prefix.length < 2) {
      const { done, value } = await reader.read();
      if (done) break;
      prefix.push(...value.subarray(0, 2 - prefix.length));
    }
  } finally {
    void reader.cancel().catch(() => {});
  }
  return prefix[0] === 0x1f && prefix[1] === 0x8b;
}

export async function openJSON(url: string, signal?: AbortSignal) {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`${url} (${response.status})`);
  if (
    !response.body ||
    !new URL(url, location.href).pathname.endsWith(".json.gz")
  )
    return response;

  // The response may already be decoded when gzip is a Content-Encoding.
  const [body, probe] = response.body.tee();
  return new Response(
    (await isGzip(probe))
      ? body.pipeThrough(new DecompressionStream("gzip"))
      : body,
  );
}

export async function getJSON<T>(
  url: string,
  signal?: AbortSignal,
): Promise<T> {
  return (await openJSON(url, signal)).json();
}
