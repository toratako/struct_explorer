import type { Field, RecordMap, TypeRecord } from "../types.ts";
import type { RangeTuple } from "fuse.js";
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

// A loaded dataset owns its record map for its entire lifetime. Both catalog
// and inspector consume the same immutable incoming-reference index.
const indexes = new WeakMap<RecordMap, Map<string, TypeReferenceGroup[]>>();

// Index declarations by identity, so aliases, pointers and arrays resolve to
// the same target. Keep field occurrences separate even within one owner.
export function indexTypeReferences(records: RecordMap) {
  const cached = indexes.get(records);
  if (cached) return cached;
  const incoming = new Map<string, TypeReferenceGroup[]>();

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
  }
  for (const groups of incoming.values())
    if (groups.length > 1)
      groups.sort((a, b) => a.record.name.localeCompare(b.record.name));
  indexes.set(records, incoming);
  return incoming;
}
