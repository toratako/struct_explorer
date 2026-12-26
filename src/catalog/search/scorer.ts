import { searchOptions } from "./query.ts";

// Fuse allocates several arrays for every text it compares, which dominates a
// search over hundreds of thousands of names. These scorers give its scores
// without them. Fuse still finds the highlights, for the displayed rows only.
export const NO_MATCH = Infinity;

type Scorer = (text: string) => number;

// Fuse's word size. Longer patterns are compared in chunks of this length.
const CHUNK = 32;

// Counts the fewest edits that turn the pattern into any part of the text,
// using Myers' bit-parallel algorithm: one bit per pattern character.
function editDistance(pattern: string): Scorer {
  const { length } = pattern;
  // Too short to match with an error.
  if (1 / length > searchOptions.threshold)
    return (text) => (text.includes(pattern) ? 0 : length);
  const positions = new Int32Array(0x10000);
  for (let i = 0; i < length; i++) positions[pattern.charCodeAt(i)] |= 1 << i;
  const last = 1 << (length - 1);
  return (text) => {
    let increases = -1;
    let decreases = 0;
    let distance = length;
    let best = length;
    for (let i = 0; i < text.length && best; i++) {
      const equal = positions[text.charCodeAt(i)];
      const vertical = equal | decreases;
      const horizontal =
        (((equal & increases) + increases) ^ increases) | equal;
      let up = decreases | ~(horizontal | increases);
      let down = increases & horizontal;
      if (up & last) distance++;
      else if (down & last && --distance < best) best = distance;
      up <<= 1;
      down <<= 1;
      increases = down | ~(vertical | up);
      decreases = up & vertical;
    }
    return best;
  };
}

function fuzzy(pattern: string): Scorer {
  const chunks: string[] = [];
  for (let i = CHUNK; i <= pattern.length; i += CHUNK)
    chunks.push(pattern.slice(i - CHUNK, i));
  if (pattern.length % CHUNK) chunks.push(pattern.slice(-CHUNK));
  const distances = chunks.map(editDistance);
  const { length } = chunks[0];
  return (text) => {
    if (text === pattern) return 0;
    let total = 0;
    let matched = false;
    for (const distance of distances) {
      const score = distance(text) / length;
      if (score <= searchOptions.threshold) {
        matched = true;
        total += Math.max(0.001, score);
      } else total++;
    }
    return matched ? total / distances.length : NO_MATCH;
  };
}

// Reads a term the way Fuse's extended search does. Returns undefined for the
// rare forms that Fuse splits further or inverts.
export function createScorer(term: string): Scorer | undefined {
  if (/^!.|[|\p{Cc}\p{Zl}\p{Zp}]|".*".*"/u.test(term)) return undefined;
  const { operator, pattern } = (/^(?<operator>[=^'])"(?<pattern>.+)"$/u.exec(
    term,
  ) ??
    /^(?<operator>[=^'])(?<pattern>.+)$/u.exec(term) ??
    /^"(?<pattern>.+)"(?<operator>\$?)$/u.exec(term) ??
    /^(?<pattern>.+?)(?<operator>\$?)$/u.exec(term))!.groups!;
  switch (operator) {
    case "=":
      return (text) => (text === pattern ? 0 : NO_MATCH);
    case "'":
      return (text) => (text.includes(pattern) ? 0 : NO_MATCH);
    case "^":
      return (text) => (text.startsWith(pattern) ? 0 : NO_MATCH);
    case "$":
      return (text) => (text.endsWith(pattern) ? 0 : NO_MATCH);
    default:
      return fuzzy(pattern);
  }
}
