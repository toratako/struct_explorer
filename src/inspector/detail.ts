import type {
  TypeRecord,
  Field,
  Padding,
  SourceLocation,
  RecordMap,
} from "../types.ts";
import { h, bytes, hex, offset, fieldSize, fieldType } from "../ui/format.ts";
import { highlightText } from "../catalog/search/highlight.ts";
import type { TextHighlights } from "../catalog/search/matcher.ts";

export function memoryFieldLabel(
  field: Field,
  records: RecordMap,
  highlights?: TextHighlights,
) {
  const highlight = (text: string) => highlightText(text, highlights);
  const types = [...new Set([field.type, field.canonicalType])]
    .filter((text) => highlights?.has(text))
    .map(
      (text) =>
        `<small class="memory-field-type">${fieldType(field, records, text, highlight)}</small>`,
    )
    .join("");
  return fieldType(field, records, field.name, highlight) + types;
}

function metrics(items: [string, string | number][]) {
  return `<div class="metrics">${items.map(([label, value]) => `<div class="metric"><small>${label}</small><strong>${h(value)}</strong></div>`).join("")}</div>`;
}

function sourceButton(loc: SourceLocation) {
  return `<button class="source-link" data-source-file="${h(loc.file)}" data-source-line="${loc.line}">${h(loc.file)}:${loc.line}</button>`;
}

function memoryView(
  record: TypeRecord,
  records: RecordMap,
  showReserved: boolean,
) {
  if (record.kind === "enum") return "";
  // Assign shades before filtering so toggling reserved fields or selecting
  // a field does not change the remaining segments' colors.
  const colors = new Map<Field, number>();
  for (const field of record.fields)
    if (!field.reserved) colors.set(field, colors.size % 4);

  const segments: (Field | Padding)[] = [...record.fields, ...record.padding];
  segments.sort(
    (a, b) => (a.offsetBits ?? Infinity) - (b.offsetBits ?? Infinity),
  );
  const hasStrip = record.kind !== "union" && record.size != null;
  const buttons: string[] = [];
  const rows: string[] = [];
  for (const segment of segments) {
    const field = "id" in segment ? segment : undefined;
    const name = field?.name ?? "padding";
    const inspect = field ? `data-inspect-field="${h(field.id)}"` : "";
    const address = offset(segment);
    if (hasStrip && segment.offsetBits != null && (segment.sizeBits ?? 0) > 0) {
      const color =
        field && !field.reserved
          ? `data-memory-color="${colors.get(field)}"`
          : "";
      buttons.push(
        `<button class="memory-segment ${field ? (field.reserved ? "reserved" : "") : "padding"}" ${color} style="flex:${segment.sizeBits} 1 0" title="${h(`${name} · ${address} · ${(segment.sizeBits ?? 0) / 8} B`)}" aria-label="${h(name)}" ${field ? inspect : "disabled"}></button>`,
      );
    }
    if (field?.reserved && !showReserved) continue;
    const tag = field ? "button" : "div";
    const size = segment.sizeBits ?? 0;
    const sizeText = field
      ? fieldSize(field)
      : size % 8
        ? `${size} bit`
        : `${size / 8} B`;
    rows.push(
      `<${tag} class="memory-item" ${field ? `${inspect} aria-pressed="false"` : ""}><span class="memory-field-label">${field ? memoryFieldLabel(field, records) : "padding"}</span><span>${address} · ${sizeText}</span></${tag}>`,
    );
  }
  const strip = hasStrip
    ? `<div class="memory-strip">${buttons.join("")}</div><div class="memory-range"><span>0x00</span><span>${hex(record.size)}</span></div>`
    : "";
  const padding = record.padding.reduce((n, p) => n + p.sizeBits, 0);
  const search =
    record.fields.length > 10
      ? '<input class="memory-search" type="search" aria-label="Search fields" placeholder="Search fields"><p class="memory-search-status muted" role="status"></p>'
      : "";
  return `<div class="detail-label">MEMORY LAYOUT ${record.kind === "union" ? "· UNION" : ""}</div>${strip}${search}<div class="memory-list">${rows.join("")}</div>${padding ? `<div class="coverage" style="margin-top:10px">Padding ${padding / 8} B</div>` : ""}`;
}

function enumList(values: Extract<TypeRecord, { kind: "enum" }>["values"]) {
  const pageSize = 64;
  const pages: string[] = [];
  for (let i = 0; i < values.length; i += pageSize) {
    const page = values.slice(i, i + pageSize);
    const rows = page
      .map(
        (v) =>
          `<div class="memory-item"><span>${h(v.name)}</span><span>${v.value ?? "—"}</span></div>`,
      )
      .join("");
    pages.push(
      values.length <= pageSize
        ? rows
        : `<div class="enum-page" style="--rows:${page.length}">${rows}</div>`,
    );
  }
  return `<div class="memory-list">${pages.join("")}</div>`;
}

function description(comment?: string) {
  return comment ? `<p class="description">${h(comment)}</p>` : "";
}

export function renderTypeDetail(
  record: TypeRecord,
  records: RecordMap,
  showReserved: boolean,
) {
  return `${description(record.comment)}
      ${metrics([
        ["SIZE", bytes(record.size)],
        ["ALIGN", bytes(record.align)],
        ["FIELDS", record.fields.length || record.values?.length || 0],
      ])}
      ${memoryView(record, records, showReserved)}
      ${record.kind === "enum" ? enumList(record.values) : ""}
      ${sourceButton(record.location)}`;
}

export function renderFieldDetail(field: Field, records: RecordMap) {
  const variants = (field.targetVariants ?? []).flatMap((id) => {
    const target = records.get(id);
    return target
      ? [
          `<button class="source-link" data-open-target="${h(id)}">${h(target.name)} (${bytes(target.size)})</button>`,
        ]
      : [];
  });
  const kind = field.bitfield
    ? "bitfield"
    : field.relation === "pointer" || field.relation === "array"
      ? field.relation
      : "value";
  return `${description(field.comment)}
      ${metrics([
        ["OFFSET", offset(field)],
        ["SIZE", fieldSize(field)],
        ["KIND", kind],
      ])}
      <div class="detail-label">CANONICAL TYPE</div>
      <div class="canonical">${fieldType(field, records, field.canonicalType)}</div>
      ${field.target ? `<button class="source-link" style="margin-top:12px" data-open-target="${h(field.target)}">Open ${h(records.get(field.target)!.name)}</button>` : ""}
      ${variants.length ? `<div class="detail-label">TYPE VARIANTS</div><div class="memory-list">${variants.join("")}</div>` : ""}
      ${sourceButton(field.location)}`;
}
