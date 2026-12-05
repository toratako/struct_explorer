import type { TypeReferenceGroup } from "./references.ts";

export interface EmbeddingStep {
  owner: string;
  field: string;
}

// Inner-to-outer paths through actual by-value fields, never pointers or arrays.
export function embeddingPaths(
  incoming: Map<string, TypeReferenceGroup[]>,
  target: string,
  limit = 100,
  maxDepth = 8,
) {
  const paths: EmbeddingStep[][] = [];
  const queue = [{ type: target, path: [] as EmbeddingStep[], seen: [target] }];
  for (const { type, path, seen } of queue) {
    for (const { record, fields } of incoming.get(type) ?? []) {
      if (seen.includes(record.id)) continue;
      for (const field of fields) {
        if (
          field.target !== type ||
          field.relation !== "embedded" ||
          field.bitfield
        )
          continue;
        // Breadth-first traversal only encounters paths of equal or greater
        // depth from here. The first omitted path proves truncation.
        if (path.length >= maxDepth || paths.length >= limit)
          return { paths, truncated: true };
        const next = [...path, { owner: record.id, field: field.id }];
        paths.push(next);
        queue.push({ type: record.id, path: next, seen: [...seen, record.id] });
      }
    }
  }
  return { paths, truncated: false };
}
