import type { Field, RecordMap, TypeRecord } from "../types.ts";
import type { RangeTuple } from "fuse.js";
import { whenIdle } from "../ui/scheduling.ts";
import {
  compareTextMatches,
  createTextMatcher,
  type TextHighlights,
  type TextMatch,
} from "./search/matcher.ts";

export interface TypeReferenceGroup {
  record: TypeRecord;
  fields: Field[];
  highlights?: TextHighlights;
}

export function filterTypeReferences(
  groups: TypeReferenceGroup[],
  query: string,
) {
  if (!query.trim()) return groups;
  const match = createTextMatcher(
    query,
    groups.flatMap(({ record, fields }) => [
      record.name,
      record.location.file,
      ...fields.map((field) => field.name),
    ]),
    true,
  );
  const ranked: { group: TypeReferenceGroup; best: TextMatch }[] = [];
  for (const group of groups) {
    const { record } = group;
    let best: TextMatch | undefined;
    const highlights = new Map<string, RangeTuple[]>();
    // Filter in declaration order; relevance only reorders owner groups.
    const fields = group.fields.filter((field) => {
      const result = match([record.name, record.location.file, field.name]);
      if (!result) return false;
      if (!best || compareTextMatches(result, best) < 0) best = result;
      for (const [text, indices] of result.highlights) {
        const ranges = highlights.get(text) ?? [];
        for (const [start, end] of indices)
          if (!ranges.some(([a, b]) => a === start && b === end))
            ranges.push([start, end]);
        highlights.set(text, ranges);
      }
      return true;
    });
    if (best) ranked.push({ group: { record, fields, highlights }, best });
  }
  return ranked
    .sort((a, b) => compareTextMatches(a.best, b.best))
    .map(({ group }) => group);
}

type IncomingReferences = Map<string, TypeReferenceGroup[]>;

// A loaded dataset owns its record map for its entire lifetime. Both catalog
// and inspector consume the same immutable incoming-reference index.
const indexes = new WeakMap<
  RecordMap,
  { incoming: IncomingReferences; steps: Generator; complete: boolean }
>();

function indexFor(records: RecordMap) {
  let index = indexes.get(records);
  if (!index) {
    const incoming: IncomingReferences = new Map();
    const steps = collect(records, incoming);
    indexes.set(records, (index = { incoming, steps, complete: false }));
  }
  return index;
}

// Build the index ahead of the first selection, in the time frames leave over.
export async function prepareTypeReferences(
  records: RecordMap,
  signal: AbortSignal,
) {
  const index = indexFor(records);
  while (!index.complete) {
    await whenIdle();
    if (signal.aborted) return;
    const start = performance.now();
    while (!index.complete && performance.now() - start < 8)
      index.complete = Boolean(index.steps.next().done);
  }
}

// Builds whatever preparation has not reached yet.
export function indexTypeReferences(records: RecordMap) {
  const index = indexFor(records);
  while (!index.complete) index.complete = Boolean(index.steps.next().done);
  return index.incoming;
}

// Index declarations by identity, so aliases, pointers and arrays resolve to
// the same target. Keep field occurrences separate even within one owner.
function* collect(records: RecordMap, incoming: IncomingReferences) {
  const batch = 1024;
  let count = 0;

  function add(target: string, record: TypeRecord, field: Field) {
    let groups = incoming.get(target);
    if (!groups) {
      if (!records.has(target)) return;
      groups = [];
      incoming.set(target, groups);
    }
    // All fields of an owner arrive together, even when other targets intervene.
    const last = groups.at(-1);
    if (last?.record === record) last.fields.push(field);
    else groups.push({ record, fields: [field] });
  }

  for (const record of records.values()) {
    for (const field of record.fields) {
      if (field.target) add(field.target, record, field);
      else if (field.targetVariants?.length)
        for (const target of new Set(field.targetVariants))
          add(target, record, field);
    }
    if (++count % batch === 0) yield;
  }
  for (const groups of incoming.values()) {
    if (groups.length > 1)
      groups.sort((a, b) => a.record.name.localeCompare(b.record.name));
    if (++count % batch === 0) yield;
  }
}
