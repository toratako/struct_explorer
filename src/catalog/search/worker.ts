import {
  createTypeSearch,
  type SearchRecord,
  type SearchResult,
} from "./engine.ts";
import { SEARCH_PAGE_SIZE, type PageRequest } from "./pages.ts";

// Field IDs and names travel in alternating pairs to avoid cloning a wrapper
// object for every member. Consecutive fragments can belong to one large type.
export type RecordBatch = (Omit<SearchRecord, "fields"> & {
  fields: string[];
})[];

export interface SearchRequest {
  generation: number;
  query: string;
  anonymous: boolean;
}

const records: SearchRecord[] = [];
let search: ReturnType<typeof createTypeSearch> | undefined;
let generation = 0;
let results: SearchResult[] = [];

function page(start: number) {
  return results
    .slice(start, start + SEARCH_PAGE_SIZE)
    .map(({ record: { id, kind, name }, matches, field }) => ({
      record: { id, kind, name },
      matches,
      field,
    }));
}

self.onmessage = ({
  data,
}: MessageEvent<
  SearchRequest | PageRequest | RecordBatch | "prepare" | "clear"
>) => {
  if (Array.isArray(data)) {
    for (const record of data) {
      const last = records.at(-1);
      const owner = last?.id === record.id ? last : { ...record, fields: [] };
      if (owner !== last) records.push(owner);
      for (let i = 0; i < record.fields.length; i += 2) {
        owner.fields.push({ id: record.fields[i], name: record.fields[i + 1] });
      }
    }
    return;
  }
  if (data === "clear") {
    results = [];
    return;
  }
  if (typeof data === "object" && "start" in data) {
    if (data.generation === generation)
      self.postMessage({ ...data, rows: page(data.start) });
    return;
  }
  search ??= createTypeSearch(records);
  if (data === "prepare") return;
  generation = data.generation;
  results = [];
  results = search(data.query, data.anonymous);
  // Both keyboard entry points are immediately available, including Shift+Tab.
  const last =
    Math.floor((results.length - 1) / SEARCH_PAGE_SIZE) * SEARCH_PAGE_SIZE;
  self.postMessage({
    length: results.length,
    first: page(0),
    last: last > 0 ? page(last) : [],
  });
};
