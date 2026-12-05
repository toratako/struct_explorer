import type { ContainerAnnotation, Dataset, RecordMap } from "../types.ts";
import type { InspectorTab } from "./extensions.ts";
import { findField } from "../catalog/lookup.ts";
import { embeddingPaths } from "../catalog/embedding.ts";
import { indexTypeReferences } from "../catalog/references.ts";
import { h } from "../ui/format.ts";

export function createRelationsTab(
  data: Dataset,
  records: RecordMap,
): InspectorTab {
  const contents = new Map<string, ContainerAnnotation[]>();
  const containers = new Map<string, ContainerAnnotation[]>();
  for (const annotation of data.annotations ?? []) {
    if (
      !findField(records.get(annotation.owner), annotation.field) ||
      !records.has(annotation.target)
    )
      throw new Error("Invalid container annotation target");
    const owned = contents.get(annotation.owner);
    if (owned) owned.push(annotation);
    else contents.set(annotation.owner, [annotation]);
    const stored = containers.get(annotation.target);
    if (stored) stored.push(annotation);
    else containers.set(annotation.target, [annotation]);
  }

  function renderAnnotation(annotation: ContainerAnnotation, reverse: boolean) {
    const owner = records.get(annotation.owner)!;
    const field = findField(owner, annotation.field)!;
    const target = records.get(annotation.target)!;
    return `<section class="relation-item"><div class="canonical">${h(owner.name)}.${h(field.name)}</div><button class="source-link" data-open-type="${h(reverse ? owner.id : target.id)}">Open ${h(reverse ? owner.name : target.name)}</button>${annotation.evidence.map((e) => `<button class="source-link" data-source-file="${h(e.file)}" data-source-line="${e.line}">${h(e.file)} #${e.line}${e.endLine !== e.line ? `–${e.endLine}` : ""}</button><pre class="relation-evidence">${h(e.text)}</pre>`).join("")}</section>`;
  }

  return {
    id: "relations",
    label: "Relations",
    title: "Trace nested embeddings and container contents",
    render(record, field) {
      const outgoing = (contents.get(record.id) ?? []).filter(
        (a) => !field || a.field === field.id,
      );
      const storedIn = field ? [] : (containers.get(record.id) ?? []);
      const { paths, truncated } = field
        ? { paths: [], truncated: false }
        : embeddingPaths(indexTypeReferences(records), record.id);
      return {
        count: outgoing.length + storedIn.length + paths.length,
        get html() {
          return [
            outgoing.length
              ? `<h3 class="detail-label">CONTAINS · ANNOTATED</h3>${outgoing.map((a) => renderAnnotation(a, false)).join("")}`
              : "",
            storedIn.length
              ? `<h3 class="detail-label">STORED IN · ANNOTATED</h3>${storedIn.map((a) => renderAnnotation(a, true)).join("")}`
              : "",
            paths.length
              ? `<h3 class="detail-label">EMBEDDED IN · DECLARED</h3>${paths
                  .map((path) => {
                    const outer = records.get(path.at(-1)!.owner)!;
                    const members = [...path]
                      .reverse()
                      .map((step) =>
                        findField(records.get(step.owner), step.field)!,
                      );
                    const offset = members.every((f) => f.offsetBits !== null)
                      ? members.reduce((sum, f) => sum + f.offsetBits!, 0)
                      : null;
                    return `<section class="relation-item"><button class="source-link" data-embedded-path="${h(JSON.stringify(path))}">${h([outer.name, ...members.map((f) => f.name)].join("."))}</button>${offset !== null ? `<small class="muted">Offset ${offset / 8} B</small>` : ""}</section>`;
                  })
                  .join("")}`
              : "",
            truncated
              ? '<p class="coverage">Limited to 100 paths and 8 levels</p>'
              : "",
          ].join("");
        },
      };
    },
  };
}
