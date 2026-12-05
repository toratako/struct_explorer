import type { Dataset, DatasetEntry, GetJSON } from "../types.ts";
import { yieldToInput } from "../ui/scheduling.ts";

type Column = [string, "value" | "string" | "row" | "rows"];
type Row = [number, ...unknown[]];

interface ViewerDataset extends Omit<Dataset, "records" | "references"> {
  viewerEncoding: {
    version: number;
    strings: string[];
    shapes: [Column[], Record<string, unknown>][];
  };
  records: Row[];
  references: Record<string, Row[]>;
}

// Replace each row in its original array so the packed and expanded copies
// don't both occupy the heap for the entire dataset. Snapshots are immutable.
export async function unpackViewerDataset(
  packed: ViewerDataset,
  signal?: AbortSignal,
): Promise<Dataset> {
  const { viewerEncoding, records, references, ...metadata } = packed;
  const { version, strings, shapes } = viewerEncoding;
  if (version !== 1) throw new Error("Unsupported viewer index encoding");
  if (
    !Array.isArray(records) ||
    !Array.isArray(strings) ||
    !Array.isArray(shapes) ||
    !references ||
    typeof references !== "object" ||
    Array.isArray(references)
  )
    throw new Error("Invalid viewer index tables");
  // Row assignments must create ordinary data properties, including on input
  // from an untrusted static host. "__proto__" is not a snapshot column.
  for (const [columns] of shapes)
    for (const [name] of columns)
      if (name === "__proto__") throw new Error("Invalid viewer index column");

  function unpack(row: Row) {
    if (!Array.isArray(row)) throw new Error("Invalid viewer index row");
    const [columns, defaults] = shapes[row[0]];
    if (columns.length + 1 !== row.length)
      throw new Error("Invalid viewer index row length");
    const result = { ...defaults };
    for (let index = 0; index < columns.length; index++) {
      const [key, kind] = columns[index];
      const value = row[index + 1];
      switch (kind) {
        case "string": {
          const text = typeof value === "number" ? strings[value] : value;
          if (typeof text !== "string")
            throw new Error("Invalid viewer index string");
          result[key] = text;
          break;
        }
        case "row":
          result[key] = unpack(value as Row);
          break;
        case "rows":
          result[key] = unpackRows(value as Row[]);
          break;
        case "value":
          result[key] = value;
          break;
        default:
          throw new Error("Unknown viewer index column encoding");
      }
    }
    return result;
  }

  function unpackRows(rows: Row[]) {
    if (!Array.isArray(rows)) throw new Error("Invalid viewer index rows");
    const expanded: unknown[] = rows;
    for (let i = 0; i < rows.length; i++) expanded[i] = unpack(rows[i]);
    return expanded;
  }

  // A large index contains hundreds of thousands of rows. A dataset switch
  // can cancel expansion while the previous workspace remains interactive.
  let sliceStart = performance.now();
  async function yieldIfBusy() {
    if (performance.now() - sliceStart < 8) return;
    await yieldToInput();
    signal?.throwIfAborted();
    sliceStart = performance.now();
  }
  const expandedRecords: unknown[] = records;
  for (let i = 0; i < records.length; i++) {
    expandedRecords[i] = unpack(records[i]);
    if ((i + 1) % 256 === 0) await yieldIfBusy();
  }
  let count = 0;
  for (const uses of Object.values(references)) {
    unpackRows(uses);
    if (++count % 256 === 0) await yieldIfBusy();
  }
  return {
    ...metadata,
    records: expandedRecords as Dataset["records"],
    references: references as unknown as Dataset["references"],
  };
}

export async function loadSnapshot(
  entry: DatasetEntry,
  url: URL,
  read: GetJSON,
  signal: AbortSignal,
): Promise<Dataset> {
  if (entry.viewerIndex) {
    const packed = await read<ViewerDataset>(
      new URL(entry.viewerIndex, url).href,
    );
    signal.throwIfAborted();
    if (packed.meta.id !== entry.id)
      throw new Error("Viewer index belongs to a different dataset");
    return unpackViewerDataset(packed, signal);
  }
  return read<Dataset>(url.href);
}
