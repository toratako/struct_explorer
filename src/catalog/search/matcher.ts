import Fuse, { type RangeTuple } from "fuse.js";
import {
  exclusionTerm,
  queryGroups,
  searchOptions,
  termLiteral,
} from "./query.ts";

export type TextHighlights = ReadonlyMap<string, readonly RangeTuple[]>;

export interface TextMatch {
  score: number;
  prefixes: number;
  highlights: TextHighlights;
}

export const compareTextMatches = (
  a: Pick<TextMatch, "score" | "prefixes">,
  b: Pick<TextMatch, "score" | "prefixes">,
) => a.score - b.score || b.prefixes - a.prefixes;

// Compile once per query, scoring repeated owner names/types only once. The
// caller chooses the search unit: one field or one incoming reference.
export function createTextMatcher(
  query: string,
  texts: Iterable<string>,
  fuzzy = false,
): (texts: string[]) => TextMatch | undefined {
  const empty: TextMatch = { score: 0, prefixes: 0, highlights: new Map() };
  if (!query.trim()) return () => empty;
  const fuse = new Fuse(
    [...new Set(Array.from(texts, (text) => text.toLowerCase()))],
    { ...searchOptions, isCaseSensitive: true, useExtendedSearch: true },
  );
  type Hit = {
    score: number;
    prefixes: number;
    indices: readonly RangeTuple[];
  };
  const cache = new Map<string, Map<string, Hit>>();
  function matches(term: string) {
    let hits = cache.get(term);
    if (hits) return hits;
    hits = new Map();
    const literal = termLiteral(term);
    // Ordinary terms are literal substrings in field searches. Operators keep
    // their meaning, including quoted phrases and escaped pipes.
    const pattern =
      fuzzy || /^[=^'!]/u.test(term) || term.endsWith("$") ? term : `'${term}`;
    if (literal && !["!", '"'].includes(term)) {
      for (const hit of fuse.search(pattern.toLowerCase())) {
        hits.set(hit.item, {
          score: hit.score ?? 1,
          prefixes: Number(hit.item.startsWith(literal)),
          indices: hit.matches?.[0]?.indices ?? [],
        });
      }
    }
    cache.set(term, hits);
    return hits;
  }
  const groups = queryGroups(query).map((terms) =>
    terms.map((term) => {
      const excluded = exclusionTerm(term);
      return {
        excluded: excluded !== undefined,
        hits: matches(excluded ?? term),
      };
    }),
  );
  return (texts) => {
    let best: TextMatch | undefined;
    const values = [...new Set(texts)].map((text) => ({
      text,
      key: text.toLowerCase(),
    }));
    for (const group of groups) {
      const highlights = new Map<string, RangeTuple[]>();
      let score = 0,
        prefixes = 0,
        count = 0,
        accepted = true;
      for (const { excluded, hits } of group) {
        const found = values.flatMap(({ text, key }) => {
          const hit = hits.get(key);
          return hit ? [{ text, hit }] : [];
        });
        if (excluded ? found.length > 0 : found.length === 0) {
          accepted = false;
          break;
        }
        if (excluded) continue;
        found.sort((a, b) => compareTextMatches(a.hit, b.hit));
        score += found[0].hit.score;
        prefixes += found[0].hit.prefixes;
        count++;
        for (const { text, hit } of found)
          highlights.set(text, [
            ...(highlights.get(text) ?? []),
            ...hit.indices,
          ]);
      }
      if (!accepted) continue;
      const match = { score: count ? score / count : 1, prefixes, highlights };
      if (!best || compareTextMatches(match, best) < 0) best = match;
    }
    return best;
  };
}
