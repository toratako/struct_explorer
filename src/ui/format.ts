import type { Field, RecordMap } from "../types.ts";

const escapeHTML = (value: unknown) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      (
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        }) as Record<string, string>
      )[c],
  );
const byteCount = new Intl.NumberFormat();
const bytes = (value: number | null) =>
  value == null ? "—" : `${byteCount.format(value)} B`;
const hex = (value: number | null) =>
  value == null
    ? "—"
    : `0x${Math.floor(value).toString(16).toUpperCase().padStart(2, "0")}`;
const offset = (field: Pick<Field, "offsetBits">) =>
  field.offsetBits == null
    ? "—"
    : hex(field.offsetBits / 8) +
      (field.offsetBits % 8 ? `.${field.offsetBits % 8}` : "");
const fieldSize = (field: Pick<Field, "bitfield" | "sizeBits" | "size">) =>
  field.bitfield
    ? field.sizeBits == null
      ? "—"
      : `${field.sizeBits} bit`
    : bytes(field.size);
const fieldType = (
  field: Field,
  records: RecordMap,
  text = field.type,
  renderText: (text: string) => string = escapeHTML,
) => {
  const target = field.target && records.get(field.target);
  return target
    ? `<span class="type-name" data-kind="${target.kind}">${renderText(text)}</span>`
    : renderText(text);
};

export { escapeHTML as h, bytes, hex, offset, fieldSize, fieldType };
