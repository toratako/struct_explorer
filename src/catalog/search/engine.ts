import type { Field, TypeRecord } from "../../types.ts";
import Fuse, { type RangeTuple } from "fuse.js";
import {
  exclusionTerm,
  queryGroups,
  searchOptions,
  termLiteral,
} from "./query.ts";
import { createScorer, NO_MATCH } from "./scorer.ts";

type SearchField = Pick<Field, "id" | "name">;
export type SearchRecord = Pick<
  TypeRecord,
  "id" | "kind" | "name" | "tag" | "aliases" | "anonymous"
> & {
  fields: SearchField[];
};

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

// Broad queries match most types, but only a few pages are ever displayed.
// Results stay ranked numbers until a caller asks for a range of them.
export type SearchResults = Pick<SearchResult[], "length" | "slice">;

interface Term {
  pattern: string;
  // By text number, shared by every occurrence of the text.
  scores: Float64Array;
  prefixes: Uint8Array;
  // The best occurrence in each type, or -1.
  hits: Int32Array;
}

interface Rank {
  score: number;
  prefixes: number;
  member: boolean;
  terms: Term[];
}

const options = {
  ...searchOptions,
  isCaseSensitive: true, // Both the texts and the queries are case-folded.
  useExtendedSearch: true,
};

const compareRanks = (a: Rank, b: Rank) =>
  a.score - b.score ||
  b.prefixes - a.prefixes ||
  Number(a.member) - Number(b.member);

const typeNames = ({ name, tag, aliases }: SearchRecord) =>
  [...new Set([name, tag, ...aliases])].filter(Boolean);

// Common field names occur in many declarations. Number each distinct string
// once and list the occurrences in declaration order: type names and aliases,
// then fields.
function indexTexts(records: SearchRecord[]) {
  const numbers = new Map<string, number>();
  const counts: number[] = [];
  const occurrences: number[] = [];
  const starts = new Uint32Array(records.length + 1);
  const members = new Uint32Array(records.length);
  let total = 0;
  const add = (name: string) => {
    // Fuse skips blank texts. No term matches an empty one here.
    const text = name.trim() && name.toLowerCase();
    if (text) total++;
    let number = numbers.get(text);
    if (number === undefined) {
      number = counts.length;
      numbers.set(text, number);
      counts.push(0);
    }
    counts[number]++;
    occurrences.push(number);
  };
  records.forEach((record, order) => {
    typeNames(record).forEach(add);
    members[order] = occurrences.length;
    for (const { name } of record.fields) add(name);
    starts[order + 1] = occurrences.length;
  });
  const texts = [...numbers.keys()];
  return {
    texts,
    counts,
    // Texts of several words, such as the names of anonymous types.
    phrases: [...texts.keys()].filter((i) => /\s/u.test(texts[i])),
    total,
    occurrences: Uint32Array.from(occurrences),
    starts,
    members,
  };
}

export function createTypeSearch(records: SearchRecord[]) {
  const { texts, counts, phrases, total, occurrences, starts, members } =
    indexTexts(records);
  let fuse: Fuse<string> | undefined;

  function findTerm(term: string): Term {
    const pattern = term.toLowerCase();
    const literal = termLiteral(term);
    const scores = new Float64Array(texts.length).fill(NO_MATCH);
    const prefixes = new Uint8Array(texts.length);
    const score = createScorer(pattern);
    if (score)
      for (let i = 0; i < texts.length; i++) scores[i] = score(texts[i]);
    else {
      fuse ??= new Fuse(texts, options);
      for (const match of fuse.search(pattern))
        scores[match.refIndex] = match.score ?? 1;
    }
    for (let i = 0; i < texts.length; i++)
      if (scores[i] < NO_MATCH && texts[i].startsWith(literal)) prefixes[i] = 1;

    const hits = new Int32Array(records.length).fill(-1);
    for (let order = 0; order < records.length; order++) {
      let best = NO_MATCH;
      let prefix = 0;
      for (let i = starts[order]; i < starts[order + 1]; i++) {
        const text = occurrences[i];
        if (
          scores[text] < best ||
          (scores[text] === best && prefixes[text] > prefix)
        ) {
          hits[order] = i;
          best = scores[text];
          prefix = prefixes[text];
        }
      }
    }
    return { pattern, scores, prefixes, hits };
  }

  // Ordinary multi-word queries follow Fuse's token search: rare words weigh
  // more, and each text of a type that matches any of them improves its score.
  function weighTexts(terms: Term[]) {
    const weighted = new Float64Array(texts.length);
    let possible = 0;
    for (const { pattern, scores } of terms) {
      let found = 0;
      const exact = scores.indexOf(0);
      if (exact >= 0) found += counts[exact];
      for (const i of phrases)
        if (scores[i] < NO_MATCH && texts[i].split(/\s+/u).includes(pattern))
          found += counts[i];
      const weight = Math.log(1 + (total - found + 0.5) / (found + 0.5));
      possible += weight;
      for (let i = 0; i < texts.length; i++)
        if (scores[i] < NO_MATCH) weighted[i] += weight * (1 - scores[i]);
    }
    return weighted.map((weight) => Math.max(0.001, 1 - weight / possible));
  }

  return (query: string, showAnonymous = false): SearchResults => {
    const q = query.trim();
    const cache = new Map<string, Term>();
    const cached = (term: string) => {
      let found = cache.get(term);
      if (!found) cache.set(term, (found = findTerm(term)));
      return found;
    };
    const groups = (q ? queryGroups(q) : [[]]).flatMap((group) => {
      const required: Term[] = [];
      const excluded: Term[] = [];
      for (const term of group) {
        const positive = exclusionTerm(term);
        const found = cached(positive ?? term);
        if (positive !== undefined) excluded.push(found);
        // One word without matches settles the group, however many follow.
        else if (found.hits.every((hit) => hit < 0)) return [];
        else required.push(found);
      }
      return [{ required, excluded }];
    });
    const weights =
      !/[=^!'"|$]/u.test(q) && groups[0]?.required.length > 1
        ? weighTexts(groups[0].required)
        : undefined;

    function rank(order: number): Rank | undefined {
      let best: Rank | undefined;
      for (const { required: terms, excluded } of groups) {
        // Exclude the whole type if any name matches the inverse operand.
        if (
          terms.some(({ hits }) => hits[order] < 0) ||
          excluded.some(({ hits }) => hits[order] >= 0)
        )
          continue;
        let score = 0;
        let prefixes = 0;
        let member = false;
        for (const term of terms) {
          const hit = term.hits[order];
          // Fuse raises a perfect score so that it can be weighted.
          score += term.scores[occurrences[hit]] || Number.EPSILON;
          prefixes += term.prefixes[occurrences[hit]];
          member ||= hit >= members[order];
        }
        score = terms.length ? score / terms.length : 1;
        if (weights) {
          score = 1;
          for (let i = starts[order]; i < starts[order + 1]; i++)
            score *= weights[occurrences[i]];
        }
        const found = { score, prefixes, member, terms };
        if (!best || compareRanks(found, best) < 0) best = found;
      }
      return best;
    }

    // Many types share a score, and those are visited in their final order.
    const ranking = new Map<number, number[][]>();
    const most = Math.max(0, ...groups.map(({ required }) => required.length));
    for (let order = 0; order < records.length; order++) {
      const found = rank(order);
      if (!found || (!showAnonymous && records[order].anonymous)) continue;
      let ties = ranking.get(found.score);
      if (!ties) ranking.set(found.score, (ties = []));
      const tie = 2 * (most - found.prefixes) + Number(found.member);
      (ties[tie] ??= []).push(order);
    }
    const ranked = [...ranking.keys()]
      .sort((a, b) => a - b)
      .flatMap((score) => ranking.get(score)!.flat());

    function result(order: number): SearchResult {
      const record = records[order];
      const names = typeNames(record);
      const { terms } = rank(order)!;
      const hits = terms.map(({ pattern, scores, prefixes, hits }) => {
        const occurrence = hits[order];
        const text = occurrences[occurrence];
        const field = record.fields[occurrence - members[order]] ?? null;
        return {
          occurrence,
          field,
          text: field?.name ?? names[occurrence - starts[order]],
          score: scores[text],
          prefix: prefixes[text],
          indices: Fuse.match(pattern, texts[text], options).indices ?? [],
        };
      });
      const [closest] = hits
        .filter(({ field }) => field)
        .sort(
          (a, b) =>
            a.score - b.score ||
            b.prefix - a.prefix ||
            a.occurrence - b.occurrence,
        );
      const highlights = new Map<number, SearchMatch>();
      for (const { occurrence, field, text, indices } of hits) {
        const previous = highlights.get(occurrence)?.indices ?? [];
        highlights.set(occurrence, {
          text,
          field,
          indices: [...previous, ...indices],
        });
      }
      return {
        record,
        field: closest?.field ?? null,
        matches: [...highlights.values()],
      };
    }
    return {
      length: ranked.length,
      slice: (start, end) => ranked.slice(start, end).map(result),
    };
  };
}
