import type { Dataset } from "../types.ts";
import { h } from "../ui/format.ts";

type Reference = Dataset["references"][string][number];

// Keep disclosure state across tabs, scoped to the current dataset and selection.
export function createReferenceList(container: HTMLElement) {
  let referenceKey = "";
  let groupedRefs: Reference[] | undefined;
  const referenceGroups = new Map<string, Reference[]>();
  const openReferenceFiles = new Set<string>();

  function referenceItems(refs: Reference[]) {
    return refs
      .map(
        (ref) =>
          `<button class="ref-item" data-source-file="${h(ref.file)}" data-source-line="${ref.line}"><span class="ref-function">${h(ref.function)}()</span><span class="ref-location">line ${ref.line}</span><div class="ref-text">${h(ref.text)}</div></button>`,
      )
      .join("");
  }

  function renderReferences(refs: Reference[], key: string) {
    if (key !== referenceKey) {
      referenceKey = key;
      openReferenceFiles.clear();
    }
    if (refs !== groupedRefs) {
      groupedRefs = refs;
      referenceGroups.clear();
      for (const ref of refs) {
        const group = referenceGroups.get(ref.file);
        if (group) group.push(ref);
        else referenceGroups.set(ref.file, [ref]);
      }
    }
    return [...referenceGroups]
      .map(([file, items]) => {
        const open = openReferenceFiles.has(file);
        const name = file.split("/").at(-1)!;
        const directory = file.slice(0, file.length - name.length);
        return `<details class="ref-file" data-ref-file="${h(file)}" ${open ? "open" : ""}><summary title="${h(file)}"><svg class="ref-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg><span class="ref-file-label"><span class="ref-file-name">${h(name)}</span><span class="ref-directory">${h(directory)}</span></span><span class="ref-file-count">${items.length}<span class="sr-only">${items.length === 1 ? " reference" : " references"}</span></span></summary><div class="ref-file-items">${open ? referenceItems(items) : ""}</div></details>`;
      })
      .join("");
  }

  function rememberOpenFiles() {
    for (const group of container.querySelectorAll<HTMLDetailsElement>(
      ".ref-file",
    )) {
      if (group.open) openReferenceFiles.add(group.dataset.refFile!);
      else openReferenceFiles.delete(group.dataset.refFile!);
    }
  }

  container.addEventListener(
    "toggle",
    (event) => {
      const group = event.target;
      if (
        !(group instanceof HTMLDetailsElement) ||
        !group.matches(".ref-file") ||
        !container.contains(group)
      )
        return;
      const file = group.dataset.refFile!;
      if (group.open) {
        openReferenceFiles.add(file);
        const items = group.querySelector<HTMLElement>(".ref-file-items")!;
        if (!items.childElementCount)
          items.innerHTML = referenceItems(referenceGroups.get(file) ?? []);
      } else openReferenceFiles.delete(file);
    },
    true,
  );

  return {
    render: renderReferences,
    rememberOpenFiles,
    reset() {
      referenceKey = "";
      groupedRefs = undefined;
      referenceGroups.clear();
      openReferenceFiles.clear();
    },
  };
}
