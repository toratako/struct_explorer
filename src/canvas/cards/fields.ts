import { filterFields } from "../../catalog/fields.ts";
import type { TypeRecord, Workspace } from "../../types.ts";
import type { TextHighlights } from "../../catalog/search/matcher.ts";

export interface FieldFilter {
  query?: string;
  linkedOnly?: boolean;
  limit?: number;
}

export function cardFields(
  record: TypeRecord,
  state: Workspace,
  filter: FieldFilter = {},
  expanded = state.expanded.includes(record.id),
  connected: ReadonlySet<string> = new Set(),
): {
  fields: TypeRecord["fields"];
  values: NonNullable<TypeRecord["values"]>;
  total: number;
  // Omitted matches before each displayed row, plus the trailing gap.
  gaps: number[];
  nextLimit: number;
  highlights: Map<string, TextHighlights>;
} {
  const limit = filter.limit ?? (expanded ? Infinity : 10);
  if (record.kind === "enum")
    return {
      fields: [],
      values:
        limit >= record.values.length
          ? record.values
          : record.values.slice(0, limit),
      total: record.values.length,
      gaps: [],
      nextLimit: Math.min(record.values.length, limit + 25),
      highlights: new Map(),
    };
  const { fields: matches, highlights } = filterFields(
    record.fields,
    state.showReserved,
    filter,
  );
  const fields: TypeRecord["fields"] = [];
  const gaps: number[] = [];
  let omitted = 0;
  let nextLimit = Math.min(limit, matches.length);
  let nextCount = 0;
  for (const [index, field] of matches.entries()) {
    if (index < limit || connected.has(field.id)) {
      gaps.push(omitted);
      omitted = 0;
      fields.push(field);
    } else {
      omitted++;
      // Advance through unseen matches, not rows already pinned by a connection.
      if (nextCount < 25) {
        nextLimit = index + 1;
        nextCount++;
      }
    }
  }
  gaps.push(omitted);
  return {
    fields,
    values: [],
    total: matches.length,
    gaps,
    nextLimit,
    highlights,
  };
}
