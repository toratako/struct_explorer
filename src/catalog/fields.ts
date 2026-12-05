import type { Field } from "../types.ts";
import { createTextMatcher, type TextHighlights } from "./search/matcher.ts";

const fieldTexts = (field: Field) =>
  [field.name, field.type, field.canonicalType].filter(Boolean);

export function filterFields(
  fields: Field[],
  showReserved: boolean,
  { query = "", linkedOnly = false }: { query?: string; linkedOnly?: boolean },
) {
  const eligible = fields.filter(
    (field) =>
      (showReserved || !field.reserved) &&
      (!linkedOnly || field.target !== null),
  );
  const highlights = new Map<string, TextHighlights>();
  if (!query.trim()) return { fields: eligible, highlights };
  const match = createTextMatcher(query, eligible.flatMap(fieldTexts));
  return {
    fields: eligible.filter((field) => {
      const result = match(fieldTexts(field));
      if (!result) return false;
      highlights.set(field.id, result.highlights);
      return true;
    }),
    highlights,
  };
}
