import type { Field, InspectorContext, TypeRecord } from "../types.ts";
import { filterFields } from "../catalog/fields.ts";
import { closest } from "../ui/dom.ts";
import { h, fieldType } from "../ui/format.ts";
import {
  memoryFieldLabel,
  renderFieldDetail,
  renderTypeDetail,
} from "./detail.ts";
import type { InspectorTab } from "./extensions.ts";
import { createReferenceList } from "./references.ts";

export function createInspectorPane(
  summary: HTMLElement,
  tablist: HTMLElement,
  content: HTMLElement,
  idPrefix = "",
) {
  let tab = "detail";
  let fieldQuery = "";
  let extensions: {
    extension: InspectorTab;
    button: HTMLButtonElement;
    count: HTMLElement;
  }[] = [];
  let selection:
    | { context: InspectorContext; record?: TypeRecord; field?: Field }
    | undefined;
  let rendered:
    | {
        data: InspectorContext["data"];
        record: TypeRecord | undefined;
        field: Field | undefined;
        tab: string;
        showReserved: boolean;
      }
    | undefined;
  const references = createReferenceList(content);
  let refs: InspectorContext["data"]["references"][string] = [];
  const extensionViews = new Map<string, ReturnType<InspectorTab["render"]>>();
  let pressedRow: HTMLElement | null = null;

  function addTab(id: string, label: string, title?: string) {
    const button = document.createElement("button");
    button.type = "button";
    button.id = `${idPrefix}tab-${id}`;
    button.dataset.tab = id;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-controls", content.id);
    button.setAttribute("aria-selected", String(id === tab));
    button.tabIndex = id === tab ? 0 : -1;
    button.textContent = label;
    if (title) button.title = title;
    const count = document.createElement("span");
    if (id !== "detail") button.append(" ", count);
    tablist.append(button);
    return { button, count };
  }

  const detailTab = addTab("detail", "Definition");
  const referencesTab = addTab(
    "references",
    "Field references",
    "Find field uses in source code",
  );
  referencesTab.count.id = `${idPrefix}ref-count`;
  content.setAttribute("aria-labelledby", detailTab.button.id);

  function filterMemoryRows() {
    if (!selection?.record) return;
    const { context, record } = selection;
    const list = content.querySelector<HTMLElement>(".memory-list");
    const status = content.querySelector<HTMLElement>(".memory-search-status");
    if (!list || !status) return;
    const { fields, highlights } = filterFields(
      record.fields,
      context.state.showReserved,
      {
        query: fieldQuery,
      },
    );
    const matches = new Map(fields.map((field) => [field.id, field]));
    const searching = Boolean(fieldQuery.trim());
    for (const row of list.querySelectorAll<HTMLElement>(".memory-item")) {
      const id = row.dataset.inspectField;
      const hidden = id === undefined ? searching : !matches.has(id);
      if (row.hidden !== hidden) row.hidden = hidden;
      const field = id === undefined ? undefined : matches.get(id);
      if (field) {
        row.querySelector<HTMLElement>(".memory-field-label")!.innerHTML =
          memoryFieldLabel(field, context.records, highlights.get(field.id));
      }
    }
    list.hidden = searching && !matches.size;
    status.textContent = list.hidden ? "No matching fields" : "";
  }

  content.addEventListener("input", (event) => {
    const search = closest<HTMLInputElement>(event, ".memory-search");
    if (!search) return;
    fieldQuery = search.value;
    filterMemoryRows();
  });

  function update() {
    if (!selection) return;
    const { context, record, field } = selection;
    const { data, state } = context;
    const showReserved =
      record?.kind !== "enum" &&
      !field &&
      tab === "detail" &&
      state.showReserved;
    const selectionChanged =
      rendered?.data !== data ||
      rendered.record !== record ||
      rendered.field !== field;
    if (
      selectionChanged ||
      rendered?.tab !== tab ||
      rendered.showReserved !== showReserved
    ) {
      if (rendered?.data !== data || rendered.record !== record)
        fieldQuery = "";
      if (rendered?.tab === "references") references.rememberOpenFiles();
      if (selectionChanged) updateSummary(context, record, field);
      rendered = { data, record, field, tab, showReserved };
      pressedRow = null;
      renderContent(context, record, field, showReserved);
      if (fieldQuery && tab === "detail") {
        const search =
          content.querySelector<HTMLInputElement>(".memory-search");
        if (search) {
          search.value = fieldQuery;
          filterMemoryRows();
        }
      }
    }
    // The type tab stays mounted while the selected field changes.
    if (!field && tab === "detail") {
      const id = state.selection?.field;
      if (pressedRow?.dataset.inspectField !== (id ?? undefined)) {
        pressedRow?.setAttribute("aria-pressed", "false");
        pressedRow = id
          ? content.querySelector(
              `.memory-item[data-inspect-field="${CSS.escape(id)}"]`,
            )
          : null;
        pressedRow?.setAttribute("aria-pressed", "true");
      }
    }
  }

  function updateSummary(
    { data, records }: InspectorContext,
    record: TypeRecord | undefined,
    field: Field | undefined,
  ) {
    extensionViews.clear();
    if (!record) {
      delete summary.dataset.kind;
      summary.innerHTML =
        '<div class="selection-title muted">Select a type</div>';
      refs = [];
      referencesTab.count.textContent = "";
      for (const { count } of extensions) count.textContent = "";
      return;
    }
    const item = field ?? record;
    if (field) refs = data.references[field.id] ?? [];
    else {
      const unique = new Map<string, (typeof refs)[number]>();
      for (const member of record.fields)
        for (const ref of data.references[member.id] ?? [])
          unique.set(`${ref.file}:${ref.line}:${ref.column}`, ref);
      refs = [...unique.values()];
    }
    for (const { extension, count } of extensions) {
      const view = extension.render(record, field);
      count.textContent = view.count ? String(view.count) : "";
      extensionViews.set(extension.id, view);
    }
    summary.dataset.kind = field ? "field" : record.kind;
    let type = "";
    if (field) type = fieldType(field, records);
    else if (record.tag && record.tag !== record.name)
      type = h(`${record.kind} ${record.tag}`);
    else if (!record.tag)
      type = h(
        record.aliases.filter((alias) => alias !== record.name).join(", "),
      );
    summary.innerHTML = `${field ? "" : `<div class="selection-kind">${record.kind.toUpperCase()}</div>`}<h2 class="selection-title">${h(item.name)}</h2>${type ? `<div class="selection-type">${type}</div>` : ""}`;
    referencesTab.count.textContent = String(refs.length);
  }

  function renderContent(
    { data, records }: InspectorContext,
    record: TypeRecord | undefined,
    field: Field | undefined,
    showReserved: boolean,
  ) {
    tablist.querySelectorAll<HTMLElement>("[data-tab]").forEach((button) => {
      const active = button.dataset.tab === tab;
      button.setAttribute("aria-selected", String(active));
      button.tabIndex = active ? 0 : -1;
    });
    content.setAttribute("aria-labelledby", `${idPrefix}tab-${tab}`);
    if (!record) {
      content.replaceChildren();
      return;
    }
    if (tab === "references") {
      const coverage = data.meta.referenceCoverage;
      const coverageNotice =
        coverage.parsed < coverage.total
          ? `<p class="coverage">Analyzed ${coverage.parsed}/${coverage.total} files</p>`
          : "";
      const key = `${data.meta.id}:${data.meta.commit}:${record.id}:${field?.id ?? ""}`;
      content.innerHTML = coverageNotice + references.render(refs, key);
    } else {
      content.innerHTML =
        extensionViews.get(tab)?.html ??
        (field
          ? renderFieldDetail(field, records)
          : renderTypeDetail(record, records, showReserved));
    }
  }

  tablist.addEventListener("click", (event) => {
    const button = closest(event, "[data-tab]");
    if (button) {
      tab = button.dataset.tab!;
      update();
    }
  });
  tablist.addEventListener("keydown", (event) => {
    const tabs = [...tablist.querySelectorAll<HTMLElement>("[data-tab]")];
    const index = tabs.findIndex((el) => el === event.target);
    if (
      index < 0 ||
      !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)
    )
      return;
    event.preventDefault();
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? tabs.length - 1
          : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) %
            tabs.length;
    tabs[next].click();
    tabs[next].focus();
  });

  return {
    render(context: InspectorContext, record?: TypeRecord, field?: Field) {
      selection = { context, record, field };
      update();
    },
    setExtensions(tabs: InspectorTab[]) {
      for (const { button } of extensions) button.remove();
      tab = "detail";
      extensions = tabs.map((extension) => ({
        extension,
        ...addTab(extension.id, extension.label, extension.title),
      }));
      selection = undefined;
      rendered = undefined;
      refs = [];
      extensionViews.clear();
      references.reset();
      pressedRow = null;
    },
  };
}
