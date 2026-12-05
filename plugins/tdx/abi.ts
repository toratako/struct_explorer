import type { InspectorTab } from "../../src/inspector/extensions.ts";
import { h } from "../../src/ui/format.ts";

interface AbiRow {
  scope: string;
  "Field Name": string;
  version?: string | number;
  [key: string]: unknown;
}

function readTable(input: unknown): { archive?: string; fields: AbiRow[] } {
  if (
    !input ||
    typeof input !== "object" ||
    !("fields" in input) ||
    !Array.isArray(input.fields) ||
    !input.fields.every(
      (row: unknown) =>
        row !== null &&
        typeof row === "object" &&
        "scope" in row &&
        typeof row.scope === "string" &&
        "Field Name" in row &&
        typeof row["Field Name"] === "string" &&
        (!("version" in row) ||
          typeof row.version === "string" ||
          typeof row.version === "number"),
    ) ||
    ("archive" in input && typeof input.archive !== "string")
  )
    throw new Error("Invalid TDX ABI table.");
  return input as { archive?: string; fields: AbiRow[] };
}

export function createAbiTab(input: unknown): InspectorTab {
  const table = readTable(input);
  const versions = new Set<string>();
  const fieldsByScope = new Map<string, Map<string, AbiRow[]>>();
  for (const row of table.fields) {
    if (row.version !== undefined) versions.add(String(row.version));
    let names = fieldsByScope.get(row.scope);
    if (!names) {
      names = new Map();
      fieldsByScope.set(row.scope, names);
    }
    const name = row["Field Name"].toLowerCase();
    const rows = names.get(name);
    if (rows) rows.push(row);
    else names.set(name, [row]);
  }
  const notice = `<div class="abi-notice">ABI tables${versions.size ? ` ${h([...versions].join(", "))}` : ""}${table.archive ? `<br>${h(table.archive)}` : ""}<br>Field name matches. Implementation mapping is unverified.</div>`;
  return {
    id: "tdx-abi",
    label: "ABI",
    fieldOnly: true,
    render(record, field) {
      const file = record.location.file;
      const scope = file.includes("tdx_tdvps")
        ? "vcpu_scope_metadata"
        : file.includes("td_control_structures")
          ? "td_scope_metadata"
          : file.includes("tdx_global")
            ? "global_metadata"
            : null;
      const matches =
        field && scope
          ? (fieldsByScope.get(scope)?.get(field.name.toLowerCase()) ?? [])
          : [];
      return {
        count: matches.length,
        get html() {
          return (
            notice +
            (matches.length
              ? matches
                  .map(
                    (row) =>
                      `<article class="abi-card"><span class="abi-badge">${h(row.Class)}</span><h3>${h(row["Field Name"])}</h3><p class="abi-id">${h(row["Base FIELD_ID (Hex)"])}</p><p class="description">${h(Array.isArray(row.Description) ? row.Description.join("\n") : row.Description)}</p><div class="abi-access">${Object.entries(
                        row,
                      )
                        .filter(
                          ([key]) =>
                            key.includes("Access") && !key.includes("Mask"),
                        )
                        .map(
                          ([key, value]) =>
                            `<span class="abi-badge" title="${h(key)}">${h(key.replace(" for a Production TD", " (prod)").replace(" for a Debug TD", " (debug)"))} ${h(value)}</span>`,
                        )
                        .join("")}</div></article>`,
                  )
                  .join("")
              : `<p class="muted">${field ? "No ABI entries with this field name" : "Select a field"}</p>`)
          );
        },
      };
    },
  };
}
