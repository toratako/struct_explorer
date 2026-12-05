import type { SearchResult } from "./engine.ts";

export const SEARCH_PAGE_SIZE = 96;

export interface SearchPages {
  length: number;
  read: (start: number, show: (rows: SearchResult[]) => void) => void;
}

export interface PageRequest {
  generation: number;
  start: number;
}

export type SearchReply =
  | { length: number; first: SearchResult[]; last: SearchResult[] }
  | (PageRequest & { rows: SearchResult[] });
