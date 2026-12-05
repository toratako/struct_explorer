export const searchOptions = {
  includeScore: true,
  includeMatches: true,
  threshold: 0.3,
  ignoreLocation: true,
  ignoreFieldNorm: true,
  shouldSort: false,
};

// Keep quoted phrases and escaped pipes intact for Fuse's extended operators.
export function queryGroups(query: string) {
  const groups: string[][] = [[]];
  for (const term of query.match(/(?:\\\||"[^"]*(?:"|$)|[^\s"|])+|\|/gu) ??
    []) {
    if (term === "|") groups.push([]);
    else groups.at(-1)!.push(term);
  }
  return groups.filter((group) => group.length);
}

export function termLiteral(term: string) {
  return term
    .replace(/^[=^']/u, "")
    .replace(/\$$/u, "")
    .replace(/^"|"$/gu, "")
    .replace(/\\\|/gu, "|")
    .toLowerCase();
}

// Negation rejects a search unit if any of its texts matches this operand.
export function exclusionTerm(term: string) {
  if (!term.startsWith("!") || term.length === 1) return undefined;
  const pattern = term.slice(1);
  return pattern.startsWith("^") || pattern.endsWith("$")
    ? pattern
    : `'${pattern}`;
}
