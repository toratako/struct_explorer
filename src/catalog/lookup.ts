import type { Dataset, Field, RecordMap, TypeRecord } from "../types.ts";

// Snapshots are immutable. Replacement datasets can reuse IDs with different
// layouts, so both indexes belong to the actual snapshot objects.
const recordIndexes = new WeakMap<Dataset, RecordMap>();
const fieldIndexes = new WeakMap<TypeRecord, Map<string, Field>>();

export function recordsById(data: Dataset): RecordMap {
  let records = recordIndexes.get(data);
  if (!records) {
    records = new Map();
    for (const record of data.records) records.set(record.id, record);
    recordIndexes.set(data, records);
  }
  return records;
}

export type FieldKey = `${string}|${string}`;
export const fieldKey = (type: string, field: string): FieldKey =>
  `${type}|${field}`;

export function findField(
  record: TypeRecord | undefined,
  id: string | null | undefined,
) {
  if (!record || id == null) return undefined;
  let fields = fieldIndexes.get(record);
  if (!fields) {
    fields = new Map();
    for (const field of record.fields) fields.set(field.id, field);
    fieldIndexes.set(record, fields);
  }
  return fields.get(id);
}
