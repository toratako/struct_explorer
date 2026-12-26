import { yieldToInput } from "../../ui/scheduling.ts";
import type {
  RecordMap,
  Workspace,
  TypeRecord,
  Selection,
} from "../../types.ts";
import {
  cardFooter,
  cardRows,
  createCard,
  expandedFieldIcon,
  type CardContent,
} from "./content.ts";
import { $ } from "../../ui/dom.ts";
import { fieldKey, type FieldKey } from "../../catalog/lookup.ts";
import { createCardGeometry } from "./geometry.ts";
import { cardFields, type FieldFilter } from "./fields.ts";

const noConnections: ReadonlySet<string> = new Set();

function connectionsByType(state: Workspace) {
  const connected = new Map<string, Set<string>>();
  for (const { from, field } of state.edges) {
    let fields = connected.get(from);
    if (!fields) connected.set(from, (fields = new Set()));
    fields.add(field);
  }
  return connected;
}

const sameConnections = (a: ReadonlySet<string>, b: ReadonlySet<string>) =>
  a.size === b.size && [...b].every((field) => a.has(field));

// Own card DOM, field lookup, measurements and focus restoration across replacement.
export function createCanvasNodes({
  onResize,
  onDiscard,
}: {
  onResize: () => void;
  onDiscard: (element: HTMLElement) => void;
}) {
  const nodeElements = new Map<string, HTMLElement>();
  const fieldElements = new Map<FieldKey, HTMLButtonElement>();
  const renderedNodes = new Map<string, CardContent>();
  let prepared:
    | {
        records: RecordMap;
        proposal: Workspace;
        cards: Map<string, { content: CardContent; element: HTMLElement }>;
      }
    | undefined;
  const filters = new Map<string, FieldFilter>();
  let datasetRecords: RecordMap;
  let workspace: Workspace;
  let connectedFields = new Set<FieldKey>();
  let selectedNode: HTMLElement | undefined;
  let selectedField: HTMLButtonElement | undefined;
  const geometry = createCardGeometry(nodeElements, fieldElements, onResize);

  function describe(
    record: TypeRecord,
    state: Workspace,
    expanded: Set<string>,
    connected: ReadonlySet<string> = noConnections,
  ) {
    const cached = renderedNodes.get(record.id);
    const count =
      record.kind === "enum" ? record.values.length : record.fields.length;
    const isExpanded = count > 10 && expanded.has(record.id);
    const hasReserved =
      cached?.record === record
        ? cached.hasReserved
        : record.fields.some((f) => f.reserved);
    const showReserved = hasReserved && state.showReserved;
    const filter = filters.get(record.id);
    if (
      cached?.record === record &&
      cached.expanded === isExpanded &&
      cached.showReserved === showReserved &&
      cached.filter === filter &&
      sameConnections(cached.connected, connected)
    )
      return cached;
    return {
      record,
      expanded: isExpanded,
      hasReserved,
      showReserved,
      filter,
      connected,
      ...cardFields(record, state, filter, isExpanded, connected),
    };
  }

  // Park proposed cards in the same formatting context they will occupy on
  // commit. They cannot receive input and have no live graph identity yet.
  function prepare(
    records: RecordMap,
    proposal: Workspace,
    signal: AbortSignal,
  ) {
    const expanded = new Set(proposal.expanded);
    const connections = connectionsByType(proposal);
    let additions = 0,
      rows = 0;
    for (const node of proposal.nodes) {
      const record = records.get(node.type)!;
      const cached = renderedNodes.get(record.id);
      if (
        cached?.record === record &&
        (cached.expanded || !expanded.has(record.id)) &&
        sameConnections(
          cached.connected,
          connections.get(record.id) ?? noConnections,
        )
      )
        continue;
      if (!cached) additions++;
      const count =
        record.kind === "enum" ? record.values.length : record.fields.length;
      rows += Math.max(
        0,
        count - (cached?.fields.length ?? 0) - (cached?.values.length ?? 0),
      );
      if (additions >= 64 || rows >= 1000) return build();
    }

    async function build() {
      const cards = new Map<
        string,
        { content: CardContent; element: HTMLElement }
      >();
      const container = $("#nodes");
      function discardStaged() {
        for (const { element } of cards.values()) element.remove();
        cards.clear();
        if (prepared?.cards === cards) prepared = undefined;
      }
      signal.addEventListener("abort", discardStaged, { once: true });
      const batch = 128;
      let start = performance.now();
      let sliceRows = 0;
      let unmeasuredRows = 0;
      let lastMeasurement = start;
      const revision = geometry.revision;
      const unmeasured = new Map<HTMLElement, ReadonlySet<string>>();
      function finishSlice() {
        // Yield to input more often than we flush layout. Measuring every
        // parsing slice repeatedly lays out the growing graph; waiting until
        // publication makes one large style and layout task.
        unmeasuredRows += sliceRows;
        sliceRows = 0;
        if (
          unmeasuredRows >= 320 ||
          performance.now() - lastMeasurement >= 15
        ) {
          geometry.park(unmeasured);
          unmeasured.clear();
          unmeasuredRows = 0;
          lastMeasurement = performance.now();
        }
      }
      try {
        await yieldToInput();
        for (const node of proposal.nodes) {
          if (signal.aborted) return;
          const record = records.get(node.type)!;
          const content = describe(
            record,
            proposal,
            expanded,
            connections.get(record.id),
          );
          if (content === renderedNodes.get(record.id)) continue;
          const count = content.fields.length + content.values.length;
          const element = createCard(
            content,
            cardRows(content, records, 0, batch),
          );
          element.removeAttribute("data-node");
          element.ariaHidden = "true";
          // The empty box would still paint and take clicks, so keep it far
          // beyond any position on the canvas. Its skipped contents take no
          // focus and cost nothing in the frames before they are measured.
          element.style.left = "-10000000px";
          element.style.contentVisibility = "hidden";
          cards.set(record.id, { content, element });
          container.append(element);
          unmeasured.set(element, content.connected);
          sliceRows += Math.min(count, batch);
          const list =
            count > batch ? element.querySelector(".node-fields")! : null;
          for (let i = batch; i < count; i += batch) {
            finishSlice();
            await yieldToInput();
            if (signal.aborted) return;
            start = performance.now();
            list!.insertAdjacentHTML(
              "beforeend",
              cardRows(content, records, i, i + batch),
            );
            unmeasured.set(element, content.connected);
            sliceRows += Math.min(batch, count - i);
          }
          if (sliceRows >= batch || performance.now() - start >= 6) {
            finishSlice();
            await yieldToInput();
            start = performance.now();
          }
        }
        if (signal.aborted) return;
        if (geometry.revision !== revision)
          for (const { content, element } of cards.values())
            unmeasured.set(element, content.connected);
        geometry.park(unmeasured);
        const heights = new Map<string, number>();
        for (const { type } of proposal.nodes) {
          const card = cards.get(type)?.element ?? nodeElements.get(type)!;
          heights.set(type, geometry.cardHeight(card));
        }
        prepared = { records, proposal, cards };
        return heights;
      } catch (error) {
        discardStaged();
        signal.removeEventListener("abort", discardStaged);
        throw error;
      }
    }
  }

  function render(records: RecordMap, state: Workspace) {
    if (datasetRecords !== records || workspace !== state) filters.clear();
    datasetRecords = records;
    workspace = state;
    const container = $("#nodes");
    const present = new Set(state.nodes.map((node) => node.type));
    const expanded = new Set(state.expanded);
    const connections = connectionsByType(state);
    const connected = new Set(
      state.edges.map((e) => fieldKey(e.from, e.field)),
    );
    function forgetFields(id: string) {
      for (const field of renderedNodes.get(id)?.fields ?? [])
        fieldElements.delete(fieldKey(id, field.id));
    }
    function discard(element: HTMLElement) {
      onDiscard(element);
      geometry.unobserve(element);
      element.remove();
    }
    for (const [id, element] of nodeElements) {
      if (present.has(id)) continue;
      forgetFields(id);
      discard(element);
      nodeElements.delete(id);
      renderedNodes.delete(id);
      filters.delete(id);
    }
    // Retained rows track changed connections. Newly created rows already
    // carry the final icons, even when every edge was added by Expand all.
    for (const key of connected) {
      if (connectedFields.has(key)) continue;
      const icon = fieldElements.get(key)?.querySelector(".field-expand");
      if (icon) icon.innerHTML = expandedFieldIcon;
    }
    for (const key of connectedFields) {
      if (connected.has(key)) continue;
      const icon = fieldElements.get(key)?.querySelector(".field-expand");
      if (icon) icon.textContent = "+";
    }
    const ready = prepared;
    prepared = undefined;
    const cards =
      ready?.records === records &&
      ready.proposal.nodes === state.nodes &&
      ready.proposal.edges === state.edges &&
      ready.proposal.expanded === state.expanded &&
      ready.proposal.showReserved === state.showReserved
        ? ready.cards
        : undefined;
    if (ready && !cards) {
      for (const { element } of ready.cards.values()) element.remove();
    }
    const additions = document.createDocumentFragment();
    let nextElement = container.firstElementChild;
    for (const node of state.nodes) {
      const r = records.get(node.type)!;
      const cached = renderedNodes.get(r.id);
      const candidate = cards?.get(r.id);
      const connectedRows = connections.get(r.id) ?? noConnections;
      const built =
        candidate &&
        candidate.content.filter === filters.get(r.id) &&
        sameConnections(candidate.content.connected, connectedRows)
          ? candidate
          : undefined;
      if (candidate && !built) {
        if (candidate.element === nextElement)
          nextElement = nextElement.nextElementSibling;
        candidate.element.remove();
      }
      const content =
        built?.content ?? describe(r, state, expanded, connectedRows);
      let element = nodeElements.get(r.id);
      if (content !== cached || !element) {
        const { fields, values, total, filter, gaps } = content;
        const sameRows =
          !built &&
          cached?.record === r &&
          cached.filter?.query === filter?.query &&
          cached.values.length === values.length &&
          cached.fields.length === fields.length &&
          fields.every((field, i) => cached.fields[i] === field) &&
          cached.gaps.length === gaps.length &&
          gaps.every((gap, i) => cached.gaps[i] === gap);
        if (built || !element || cached?.record !== r) {
          if (element) {
            if (nextElement === element)
              nextElement = element.nextElementSibling;
            discard(element);
          }
          element =
            built?.element ?? createCard(content, cardRows(content, records));
          if (built) {
            element.dataset.node = r.id;
            element.ariaHidden = null;
          }
          nodeElements.set(r.id, element);
        } else {
          if (r.fields.length > 10) {
            const input =
              element.querySelector<HTMLInputElement>("[data-field-query]")!;
            const query = filter?.query ?? "";
            if (input.value !== query) input.value = query;
            element.querySelector<HTMLInputElement>(
              "[data-linked-only]",
            )!.checked = Boolean(filter?.linkedOnly);
            element.querySelector(".field-match-count")!.textContent =
              `${fields.length} / ${total}`;
          }
          if (!sameRows) {
            const rows = element.querySelector(".node-fields")!;
            rows.innerHTML = cardRows(content, records);
          }
          element.querySelector(".node-footer")!.innerHTML =
            cardFooter(content);
        }
        if (!sameRows) {
          forgetFields(r.id);
          if (fields.length) {
            for (const row of element.querySelectorAll<HTMLButtonElement>(
              ".field-row[data-field]",
            ))
              fieldElements.set(fieldKey(r.id, row.dataset.field!), row);
          }
        }
        if (built) geometry.publish(element);
        else geometry.measureCard(element);
        renderedNodes.set(r.id, content);
      }
      if (element !== nextElement) {
        if (nextElement) container.insertBefore(element, nextElement);
        else additions.appendChild(element);
      }
      nextElement = element.nextElementSibling;
      element.style.left = `${node.x}px`;
      element.style.top = `${node.y}px`;
    }
    ready?.cards.clear();
    container.append(additions);
    connectedFields = connected;
    updateSelection(state.selection);
    updateStacking(state.zOrder);
  }

  function row(type: string, field: string | null) {
    return field === null
      ? undefined
      : fieldElements.get(fieldKey(type, field));
  }

  function updateSelection(selection: Selection | null) {
    const node = selection ? nodeElements.get(selection.type) : undefined;
    const field = selection ? row(selection.type, selection.field) : undefined;
    if (node !== selectedNode) {
      selectedNode?.classList.remove("selected");
      node?.classList.add("selected");
      selectedNode = node;
    }
    if (field !== selectedField) {
      selectedField?.classList.remove("active");
      field?.classList.add("active");
      selectedField = field;
    }
  }

  function updateStacking(zOrder: string[]) {
    zOrder.forEach((id, index) => {
      const element = nodeElements.get(id)!;
      if (element) element.style.zIndex = String(index + 1);
    });
  }

  function captureFocus() {
    const focused = document.activeElement;
    const caret =
      focused instanceof HTMLInputElement ? focused.selectionStart : null;
    const cardId =
      focused?.closest<HTMLElement>("#nodes [data-node]")?.dataset.node;
    const selector =
      cardId && focused
        ? [...focused.attributes]
            .filter(
              (a) =>
                a.name.startsWith("data-") &&
                a.name !== "data-limit" &&
                a.name !== "data-collapse",
            )
            .map((a) => `[${CSS.escape(a.name)}="${CSS.escape(a.value)}"]`)
            .join("")
        : "";
    return (selection: Selection | null) => {
      if (selector && document.activeElement !== focused) {
        const replacement = focused?.isConnected
          ? (focused as HTMLElement)
          : nodeElements.get(cardId!)?.querySelector<HTMLElement>(selector);
        (
          replacement ??
          nodeElements
            .get(selection?.type ?? "")
            ?.querySelector<HTMLButtonElement>(".node-select") ??
          $("#canvas")
        ).focus({ preventScroll: true });
        if (caret !== null && replacement instanceof HTMLInputElement)
          replacement.setSelectionRange(caret, caret);
      }
    };
  }

  return {
    nodeElements,
    row,
    render,
    height: geometry.height,
    headerHeight: geometry.headerHeight,
    fieldCenter: geometry.fieldCenter,
    prepare,
    updateSelection,
    updateStacking,
    captureFocus,
    fields: (record: TypeRecord, state: Workspace) =>
      cardFields(
        record,
        state,
        filters.get(record.id),
        undefined,
        connectionsByType(state).get(record.id),
      ),
    setFilter(id: string, filter: FieldFilter) {
      filters.set(id, filter);
    },
    getFilter: (id: string) => filters.get(id) ?? {},
    clearFilter: (id: string) => filters.delete(id),
  };
}
