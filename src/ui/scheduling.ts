export function yieldToInput(): Promise<void> {
  const scheduler = (
    globalThis as { scheduler?: { yield?: () => Promise<void> } }
  ).scheduler;
  if (scheduler?.yield) return scheduler.yield();
  return new Promise((resolve) => {
    const { port1, port2 } = new MessageChannel();
    port1.onmessage = () => {
      port1.close();
      port2.close();
      resolve();
    };
    port2.postMessage(null);
  });
}

// Long loops call this between small batches of work.
export function createPacer(signal?: AbortSignal, budget = 8) {
  let start = performance.now();
  return async () => {
    if (performance.now() - start < budget) return;
    await yieldToInput();
    signal?.throwIfAborted();
    start = performance.now();
  };
}
