import type { Field, RecordMap, TypeRecord } from "../../types.ts";
import {
  h,
  bytes,
  hex,
  offset,
  fieldSize,
  fieldType,
} from "../../ui/format.ts";
import type { FieldFilter, cardFields } from "./fields.ts";
import { highlightText } from "../../catalog/search/highlight.ts";
import type { TextHighlights } from "../../catalog/search/matcher.ts";

export const expandedFieldIcon =
  '<svg viewBox="0 0 24 24"><path d="M5 12h14m-5-5 5 5-5 5"/></svg>';

export interface CardContent extends ReturnType<typeof cardFields> {
  record: TypeRecord;
  expanded: boolean;
  hasReserved: boolean;
  showReserved: boolean;
  filter?: FieldFilter;
  connected: ReadonlySet<string>;
}

export function cardFooter({
  record,
  total,
  fields,
  values,
  hasReserved,
  showReserved,
  nextLimit,
}: CardContent) {
  const visible = fields.length + values.length;
  const remaining = total - visible;
  const id = h(record.id);
  return `<button data-source-file="${h(record.location.file)}" data-source-line="${record.location.line}" title="Open definition">${h(record.location.file?.split("/").at(-1))} #${record.location.line}</button>${total > 10 ? `${remaining > 0 ? `<button data-next-fields="${id}" data-limit="${nextLimit}">Next ${Math.min(25, remaining)}</button>` : ""}<button data-more="${id}" data-collapse="${remaining === 0}">${remaining > 0 ? "Show all" : "Collapse"}</button>` : hasReserved && !showReserved ? "<span>Reserved fields hidden</span>" : ""}`;
}

function fieldRow(
  field: Field,
  records: RecordMap,
  owner: string,
  expanded: boolean,
  highlights?: TextHighlights,
) {
  const address = offset(field);
  const title = `${field.type} ${field.name}\noffset ${address} · ${fieldSize(field)}${field.comment ? "\n" + field.comment : ""}`;
  const highlight = (text: string) => highlightText(text, highlights);
  const canonical =
    field.canonicalType !== field.type && highlights?.has(field.canonicalType)
      ? `<span class="field-type">${fieldType(field, records, field.canonicalType, highlight)}</span>`
      : "";
  return `<button class="field-row${field.reserved ? " reserved" : ""}${field.target ? " linked" : ""}" data-field="${h(field.id)}" data-owner="${owner}" title="${h(title)}"><span class="field-offset">${address}</span><span class="field-text"><span class="field-name">${highlight(field.name)}</span><span class="field-type">${fieldType(field, records, field.type, highlight)}${field.bitfield ? ` : ${field.sizeBits}` : ""}</span>${canonical}</span>${field.target ? `<span class="field-expand" title="" aria-hidden="true">${expanded ? expandedFieldIcon : "+"}</span>` : ""}</button>`;
}

export function cardRows(
  content: CardContent,
  records: RecordMap,
  start = 0,
  end = Infinity,
) {
  const { record, fields, values, gaps, connected } = content;
  const owner = h(record.id);
  const count = fields.length + values.length;
  const last = Math.min(count, end);
  function gap(index: number) {
    const omitted = gaps[index];
    return omitted
      ? `<div class="field-gap" role="separator" aria-label="${omitted} fields omitted"><span aria-hidden="true">…</span></div>`
      : "";
  }
  function rows(first: number, until: number) {
    let html = "";
    for (let i = first; i < until; i++) {
      html += gap(i);
      if (record.kind === "enum") {
        const v = values[i];
        html += `<div class="field-row"><span class="field-offset">${hex(v.value)}</span><span class="field-text"><span class="field-name">${h(v.name)}</span></span></div>`;
      } else {
        const f = fields[i];
        html += fieldRow(
          f,
          records,
          owner,
          connected.has(f.id),
          content.highlights.get(f.id),
        );
      }
    }
    if (until === count) html += gap(count);
    return html;
  }
  if (count <= 128) return rows(start, last);
  let html = "";
  for (let i = start; i < last; i += 64)
    html += `<div class="field-page">${rows(i, Math.min(last, i + 64))}</div>`;
  return html;
}

export function createCard(content: CardContent, rows: string) {
  const { record: r, fields, total, filter } = content;
  const id = h(r.id),
    name = h(r.name);
  const count = r.kind === "enum" ? r.values.length : r.fields.length;
  const element = document.createElement("article");
  element.className = `struct-node ${r.kind}`;
  element.dataset.node = r.id;
  element.setAttribute("aria-label", r.name);
  element.innerHTML = `<button class="node-overview" data-overview-node="${id}" data-drag="${id}" title="${name}"><span>${name}</span></button><div class="node-detail">
      <div class="node-header" data-drag="${id}"><div class="node-eyebrow"><span>${r.kind.toUpperCase()}</span><button class="node-close" data-remove="${id}" title="Remove from canvas" aria-label="Remove ${name} from canvas">×</button></div><h2 class="node-title"><button class="node-select" data-select-node="${id}">${name}</button></h2><div class="node-meta"><span class="size">${bytes(r.size)}</span><span>align ${r.align ?? "—"}</span><span>${count} ${r.kind === "enum" ? "values" : "fields"}</span></div></div>
      ${r.fields.length > 10 ? `<div class="node-field-controls"><input type="search" data-field-query="${id}" value="${h(filter?.query ?? "")}" aria-label="Search fields in ${name}" placeholder="Search fields"><label><input type="checkbox" data-linked-only="${id}" ${filter?.linkedOnly ? "checked" : ""}> Linked only</label><span class="field-match-count" aria-live="polite">${fields.length} / ${total}</span></div>` : ""}
      <div class="node-fields">${rows}</div><div class="node-footer">${cardFooter(content)}</div></div>`;
  return element;
}
