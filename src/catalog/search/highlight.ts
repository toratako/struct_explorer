import type { RangeTuple } from "fuse.js";
import { h } from "../../ui/format.ts";
import type { TextHighlights } from "./matcher.ts";

export function highlightText(text: string, highlights?: TextHighlights) {
  return highlightMatch(text, highlights?.get(text) ?? []);
}

export function highlightMatch(text: string, indices: readonly RangeTuple[]) {
  let result = "";
  let cursor = 0;
  const ranges: RangeTuple[] = [];
  for (const [start, end] of [...indices].sort((a, b) => a[0] - b[0])) {
    const previous = ranges.at(-1);
    if (previous && start <= previous[1] + 1)
      previous[1] = Math.max(previous[1], end);
    else ranges.push([start, end]);
  }
  for (const [start, end] of ranges) {
    result += `${h(text.slice(cursor, start))}<mark>${h(text.slice(start, end + 1))}</mark>`;
    cursor = end + 1;
  }
  return result + h(text.slice(cursor));
}
