import type { RecordMap, Workspace } from "../types.ts";
import {
  filterTypeReferences,
  indexTypeReferences,
  type TypeReferenceGroup,
} from "./references.ts";
import { createResultList } from "./results.ts";
import { $, closest } from "../ui/dom.ts";
import { h } from "../ui/format.ts";
import { highlightText } from "./search/highlight.ts";

export function createReferencedBy({
  onSelect,
}: {
  onSelect: (type: string, field: string) => void;
}) {
  const button = $<HTMLButtonElement>("#referenced-by");
  const popover = $("#type-references");
  const results = $("#type-references-list");
  const filter = $("#type-references-filter");
  const search = $<HTMLInputElement>("#type-references-search");
  const status = $("#type-references-status");
  let records: RecordMap;
  let groups: TypeReferenceGroup[] = [];
  let total = 0;
  let state: Workspace;
  let listReady = false;
  let selectedType: string | undefined;
  let rendered = false;
  const list = createResultList(
    results,
    (group) => group.dataset.referenceOwner!,
    results,
    32,
  );
  let present = new Set<string>();

  const isOpen = () => popover.matches(":popover-open");

  function close(restoreFocus = false) {
    if (!isOpen()) return;
    popover.hidePopover();
    button.setAttribute("aria-expanded", "false");
    if (restoreFocus) button.focus({ preventScroll: true });
  }

  function position() {
    const anchor = button.getBoundingClientRect();
    popover.style.left = `${Math.max(8, Math.min(anchor.left, innerWidth - popover.offsetWidth - 8))}px`;
    popover.style.top = `${anchor.bottom + 6}px`;
  }

  function renderSelection(type: string | undefined) {
    if (rendered && selectedType === type) return;
    if (selectedType !== type) close();
    selectedType = type;
    rendered = true;
    const record = type ? records.get(type) : undefined;
    groups = type ? (indexTypeReferences(records).get(type) ?? []) : [];
    listReady = false;
    list.set(0, () => "");
    total = groups.reduce((n, group) => n + group.fields.length, 0);
    search.value = "";
    filter.hidden = total <= 10;
    status.textContent = `${total} / ${total}`;
    button.disabled = !record || total === 0;
    $("#referenced-by-count").textContent = record ? String(total) : "";
    button.setAttribute(
      "aria-label",
      `Referenced by${record ? ` ${total}` : ""}`,
    );
    button.title = record
      ? `${record.name} — ${total} referencing fields`
      : "Referenced by";
    $("#type-references-title").textContent = record?.name ?? "";
  }

  function renderList() {
    if (listReady) return;
    listReady = true;
    const matches = filterTypeReferences(groups, search.value);
    const count = matches.reduce((n, group) => n + group.fields.length, 0);
    status.textContent = `${count} / ${total}`;
    list.set(matches.length, (i) => {
      const { record: owner, fields, highlights } = matches[i];
      return `<section class="type-reference-group ${present.has(owner.id) ? "active" : ""}" data-reference-owner="${h(owner.id)}"><h3>${highlightText(owner.name, highlights)}</h3><p class="type-reference-location">${highlightText(owner.location.file, highlights)} #${owner.location.line}</p>${fields.map((field) => `<button class="type-reference" data-reference-owner="${h(owner.id)}" data-reference-field="${h(field.id)}" aria-label="${h(`${owner.name}.${field.name}`)}"><span>${highlightText(field.name, highlights)}</span><small>${h(field.relation === "embedded" ? "value" : field.relation)}</small></button>`).join("")}</section>`;
    });
  }

  function updatePresence() {
    const next = new Set(state.nodes.map((node) => node.type));
    for (const id of present)
      if (!next.has(id)) list.elements.get(id)?.classList.remove("active");
    for (const id of next)
      if (!present.has(id)) list.elements.get(id)?.classList.add("active");
    present = next;
  }

  function render(nextState: Workspace) {
    state = nextState;
    renderSelection(state.selection?.type);
    if (isOpen()) updatePresence();
  }

  button.addEventListener("click", (event) => {
    // Place it in the opening task: the native toggle event runs later and can
    // otherwise paint the previous position after a viewport resize.
    event.preventDefault();
    if (isOpen()) close();
    else {
      updatePresence();
      renderList();
      popover.showPopover();
      position();
      results.scrollTop = 0;
      button.setAttribute("aria-expanded", "true");
      if (!filter.hidden) search.focus({ preventScroll: true });
      else
        results
          .querySelector<HTMLButtonElement>(".type-reference")
          ?.focus({ preventScroll: true });
    }
  });
  search.addEventListener("input", () => {
    listReady = false;
    renderList();
    results.scrollTop = 0;
  });
  popover.addEventListener("toggle", () => {
    button.setAttribute("aria-expanded", String(isOpen()));
  });
  popover.addEventListener("click", (event) => {
    const reference = closest(event, "[data-reference-field]");
    if (!reference) return;
    close();
    onSelect(
      reference.dataset.referenceOwner!,
      reference.dataset.referenceField!,
    );
  });
  window.addEventListener("resize", () => {
    if (isOpen()) position();
  });

  return {
    render,
    close,
    isOpen,
    setDataset(nextRecords: RecordMap) {
      close();
      records = nextRecords;
      groups = [];
      selectedType = undefined;
      rendered = false;
    },
  };
}
