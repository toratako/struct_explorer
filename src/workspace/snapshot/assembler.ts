const QUOTE = 0x22,
  COMMA = 0x2c,
  OPEN_ARRAY = 0x5b,
  BACKSLASH = 0x5c,
  CLOSE_ARRAY = 0x5d,
  OPEN_OBJECT = 0x7b,
  CLOSE_OBJECT = 0x7d;

// Both sides of a cut need an element, or the comma there was invalid JSON.
function elementsOf(part: Record<string, unknown>, key: string) {
  const elements = part[key] as unknown[];
  if (!elements.length) throw new SyntaxError("Unexpected comma in an array");
  return elements;
}

// Parse a snapshot object while its bytes arrive. Nearly all of it is one
// top-level array, so cutting such arrays between elements bounds each parse.
export function createSnapshotAssembler(partBytes = 1 << 20) {
  const decoder = new TextDecoder();
  let snapshot: Record<string, unknown> = {};
  // The array cut by the previous part, which the next one continues.
  let open: { key: string; elements: unknown[] } | undefined;
  let text = "",
    size = 0;
  let depth = 0,
    inString = false,
    inArray = false,
    skip = 0;

  function parse(end: "" | "]}") {
    const start = open ? `{${JSON.stringify(open.key)}:[` : "";
    const part = JSON.parse(start + text + end) as Record<string, unknown>;
    if (open) {
      for (const element of elementsOf(part, open.key))
        open.elements.push(element);
      part[open.key] = open.elements;
    }
    snapshot = { ...snapshot, ...part };
    text = "";
    size = 0;
    if (!end) return;
    const key = Object.keys(part).at(-1)!;
    open = { key, elements: elementsOf(part, key) };
  }

  return {
    push(bytes: Uint8Array) {
      const length = bytes.length;
      let from = 0,
        i = skip;
      while (i < length) {
        if (inString) {
          // Most bytes are inside strings.
          let byte = 0;
          while (
            i < length &&
            (byte = bytes[i]) !== QUOTE &&
            byte !== BACKSLASH
          )
            i++;
          if (i >= length) break;
          if (byte === BACKSLASH) i += 2;
          else {
            inString = false;
            i++;
          }
          continue;
        }
        const byte = bytes[i++];
        if (byte === QUOTE) inString = true;
        else if (byte === COMMA) {
          if (depth !== 2 || !inArray || size + i - from <= partBytes) continue;
          text += decoder.decode(bytes.subarray(from, i - 1));
          from = i;
          parse("]}");
        } else if (byte === OPEN_ARRAY || byte === OPEN_OBJECT) {
          if (++depth === 2) inArray = byte === OPEN_ARRAY;
        } else if (byte === CLOSE_ARRAY || byte === CLOSE_OBJECT) depth--;
      }
      // An escape can straddle two chunks.
      skip = i - length;
      text += decoder.decode(bytes.subarray(from), { stream: true });
      size += length - from;
    },
    finish() {
      text += decoder.decode();
      parse("");
      return snapshot;
    },
  };
}
