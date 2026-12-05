import type { Field, TypeRecord } from "../../types.ts";
import Fuse, { type RangeTuple } from "fuse.js";
import {
  exclusionTerm,
  queryGroups,
  searchOptions,
  termLiteral,
} from "./query.ts";

type SearchField = Pick<Field, "id" | "name">;
export type SearchRecord = Pick<
  TypeRecord,
  "id" | "kind" | "name" | "tag" | "aliases" | "anonymous"
> & {
  fields: SearchField[];
};

interface SearchEntry {
  record: SearchRecord;
  refIndex: number;
  field: SearchField | null;
  text: string;
}

interface SearchMatch {
  text: string;
  field: SearchField | null;
  indices: readonly RangeTuple[];
}

export interface SearchResult {
  record: Pick<SearchRecord, "id" | "name" | "kind">;
  field: SearchField | null;
  matches: SearchMatch[];
}

interface RankedResult extends SearchResult {
  score: number;
  prefixes: number;
  order: number;
}

const options = {
  ...searchOptions,
  keys: ["text"],
};

const compareResults = (a: RankedResult, b: RankedResult) =>
  a.score - b.score ||
  b.prefixes - a.prefixes ||
  Number(Boolean(a.field)) - Number(Boolean(b.field)) ||
  a.order - b.order;

export function createTypeSearch(records: SearchRecord[]) {
  // Common field names occur in many declarations. Score each distinct string
  // once, then apply that score to its occurrences in declaration order.
  const names = new Map<string, SearchEntry[]>();
  let refIndex = 0;
  for (const record of records) {
    const add = (text: string, field: SearchField | null) => {
      const entry = { record, text, field, refIndex: refIndex++ };
      const key = text.toLowerCase();
      const entries = names.get(key);
      if (entries) entries.push(entry);
      else names.set(key, [entry]);
    };
    for (const name of new Set([record.name, record.tag, ...record.aliases]))
      if (name) add(name, null);
    for (const field of record.fields) add(field.name, field);
  }
  const fuse = new Fuse(
    Array.from(names.keys(), (text) => ({ text })),
    {
      ...options,
      isCaseSensitive: true, // Both the dictionary and its queries are case-folded.
      useExtendedSearch: true,
    },
  );
  let tokens: Fuse<{ record: SearchRecord; text: string[] }> | undefined;

  return (query: string, showAnonymous = false): SearchResult[] => {
    const q = query.trim();
    if (!q)
      return records
        .filter((record) => showAnonymous || !record.anonymous)
        .map((record) => ({ record, field: null, matches: [] }));

    // A single exact identifier has one score. Occurrences already follow
    // declaration order, with type names and aliases before their fields.
    if (/^=[A-Za-z_][A-Za-z_0-9]*$/u.test(q)) {
      const name = q.slice(1).toLowerCase();
      const types: SearchResult[] = [];
      const members: SearchResult[] = [];
      let previous: SearchRecord | undefined;
      for (const { record, field, text } of names.get(name) ?? []) {
        if (record === previous || (!showAnonymous && record.anonymous))
          continue;
        previous = record;
        (field ? members : types).push({
          record,
          field,
          matches: [{ text, field, indices: [[0, name.length - 1]] }],
        });
      }
      return types.concat(members);
    }

    const groups = queryGroups(q);
    // ExtendedSearch takes precedence over TokenSearch in Fuse. Use separate
    // instances so ordinary multi-word queries require every term across a type.
    const useTokens = !/[=^!'"|$]/u.test(q) && groups[0]?.length > 1;
    let tokenScores: Map<string, number> | undefined;
    if (useTokens) {
      tokens ??= new Fuse(
        records.map((record) => ({
          record,
          text: [
            ...new Set(
              [record.name, record.tag, ...record.aliases].filter(Boolean),
            ),
            ...record.fields.map((field) => field.name),
          ],
        })),
        {
          ...options,
          useTokenSearch: true,
          tokenMatch: "all",
          tokenize: /\S+/gu,
        },
      );
      tokenScores = new Map(
        tokens.search(q).map(({ item, score }) => [item.record.id, score ?? 1]),
      );
    }

    type Hit = {
      item: SearchEntry;
      score: number;
      indices: readonly RangeTuple[];
      prefix: boolean;
    };
    const compareHits = (a: Hit, b: Hit) =>
      a.score - b.score ||
      Number(b.prefix) - Number(a.prefix) ||
      Number(Boolean(a.item.field)) - Number(Boolean(b.item.field)) ||
      a.item.refIndex - b.item.refIndex;
    const cache = new Map<string, Map<string, Hit>>();
    function searchTerm(term: string) {
      let found = cache.get(term);
      if (found) return found;
      found = new Map();
      const literal = termLiteral(term);
      for (const match of fuse.search(term.toLowerCase())) {
        const { text } = match.item;
        const prefix = text.startsWith(literal);
        const score = match.score ?? 1;
        const indices = match.matches?.[0]?.indices ?? [];
        for (const item of names.get(text)!) {
          if (!showAnonymous && item.record.anonymous) continue;
          const best = found.get(item.record.id);
          if (best && best.score < score) continue;
          const hit = { item, score, indices, prefix };
          if (!best || compareHits(hit, best) < 0)
            found.set(item.record.id, hit);
        }
      }
      cache.set(term, found);
      return found;
    }

    const found = new Map<string, RankedResult>();
    for (const group of groups) {
      const required: Map<string, Hit>[] = [];
      const excluded = new Set<string>();
      for (const term of group) {
        const positive = exclusionTerm(term);
        if (positive !== undefined) {
          // Exclude the whole type if any name matches the inverse operand.
          for (const id of searchTerm(positive).keys()) excluded.add(id);
        } else required.push(searchTerm(term));
      }
      records.forEach((record, order) => {
        if (
          (!showAnonymous && record.anonymous) ||
          excluded.has(record.id) ||
          (tokenScores && !tokenScores.has(record.id)) ||
          required.some((matches) => !matches.has(record.id))
        )
          return;
        const hits = required.map((matches) => matches.get(record.id)!);
        const field =
          hits.filter(({ item }) => item.field).sort(compareHits)[0]?.item
            .field ?? null;
        const highlights = new Map<number, SearchMatch>();
        for (const hit of hits) {
          const match = highlights.get(hit.item.refIndex);
          const indices = hit.indices;
          highlights.set(hit.item.refIndex, {
            text: hit.item.text,
            field: hit.item.field,
            indices: [...(match?.indices ?? []), ...indices],
          });
        }
        const result: RankedResult = {
          record,
          field,
          matches: [...highlights.values()],
          score:
            tokenScores?.get(record.id) ??
            (hits.length
              ? hits.reduce((sum, hit) => sum + hit.score, 0) / hits.length
              : 1),
          prefixes: hits.filter(({ prefix }) => prefix).length,
          order,
        };
        const best = found.get(record.id);
        if (!best || compareResults(result, best) < 0)
          found.set(record.id, result);
      });
    }
    return [...found.values()]
      .sort(compareResults)
      .map(({ record, field, matches }) => ({ record, field, matches }));
  };
}
