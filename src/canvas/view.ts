import type {
  Point,
  GraphNode,
  RecordMap,
  Workspace,
  Selection,
} from "../types.ts";
import {
  NODE_WIDTH,
  clamp,
  bringToFront,
  expandField,
  expandAll,
  openTypeReference,
} from "../workspace/graph.ts";
import { findField } from "../catalog/lookup.ts";
import { createCanvasNodes } from "./cards/render.ts";
import { fieldTop } from "./cards/geometry.ts";
import { createCanvasEdges } from "./edges/render.ts";
import { createFocusHistory, type FocusLocation } from "./history.ts";
import { createCanvasViewport } from "./viewport/controller.ts";
import { createEdgeNavigation } from "./edges/navigation.ts";
import { createFieldPreview } from "./cards/preview.ts";
import { createCanvasLayout } from "./layout/controller.ts";
import { focusRect, placeNode, revealRect } from "./placement.ts";
import { $, closest } from "../ui/dom.ts";
import type { EmbeddingStep } from "../catalog/embedding.ts";

interface CanvasOptions {
  save: () => void;
  onSelectionChange: () => void;
  onTypesChange: () => void;
  onRemove: (type: string, withChildren?: boolean) => void;
  onLayoutError: () => void;
  onExpandError: () => void;
}
interface Drag extends Point {
  pointer: number;
  startX: number;
  startY: number;
  node: GraphNode | null | undefined;
  moved: boolean;
  edge: SVGElement | null;
}

// The app owns the saved workspace; this view owns its DOM and transient interaction state.
export function createCanvas({
  save,
  onSelectionChange,
  onTypesChange,
  onRemove,
  onLayoutError,
  onExpandError,
}: CanvasOptions) {
  let records: RecordMap, state: Workspace;
  let expansion: AbortController | undefined;
  const expandButton = $<HTMLButtonElement>("#expand-all");
  const expandLabel = $(".expand-all-label");
  const nodes = createCanvasNodes({
    onResize() {
      resized = true;
      scheduleEdges();
    },
    onDiscard: (element) => {
      if (emphasis?.element === element) stopEmphasis();
    },
  });
  const { nodeElements, fieldElements } = nodes;
  let edgeFrame = 0;
  let movedNode: GraphNode | undefined;
  let resized = false;
  let hoveredField: Selection | null = null;
  let emphasis: { element: HTMLElement; animation: Animation } | undefined;
  let focus: Selection | null = null;
  let quickZoomType: string | undefined;
  let clickedHeader: string | undefined;
  let clickedEdge: SVGElement | null = null;
  const history = createFocusHistory();
  const edges = createCanvasEdges(nodes);
  const fieldPreview = createFieldPreview((row) => {
    const field = findField(
      records?.get(row.dataset.owner!),
      row.dataset.field,
    );
    const record = field?.target && records.get(field.target);
    return record
      ? { record, records, showReserved: state.showReserved }
      : undefined;
  });
  const edgeNavigation = createEdgeNavigation({
    hover: highlightField,
    jump: (selection) =>
      navigate(() => {
        showField(selection);
        select(selection.type, selection.field);
        focusType(selection.type, selection.field, true, true);
      }),
  });
  const layout = createCanvasLayout({
    nodeHeight: nodes.height,
    save,
    renderNodes: (arrange) => renderNodes(records, state, arrange),
    applyPositions,
    fit,
    focusType: (type, field) => focusType(type, field, false),
    scheduleEdges,
    isDragging: () => Boolean(drag),
    onLayoutError,
  });
  document.documentElement.style.setProperty("--node-width", `${NODE_WIDTH}px`);

  function location(): FocusLocation {
    return structuredClone({
      focus,
      selection: state.selection,
      view: state.view,
    });
  }

  function updateHistory() {
    const present = new Set(state.nodes.map((node) => node.type));
    history.prune((entry) =>
      [entry.focus, entry.selection].every(
        (selection) => !selection || present.has(selection.type),
      ),
    );
    $<HTMLButtonElement>("#focus-back").disabled = !history.canBack;
    $<HTMLButtonElement>("#focus-forward").disabled = !history.canForward;
  }

  function navigate<T>(action: () => T): T {
    if (!state) return action();
    viewport.stop();
    const before = location();
    const result = action();
    history.record(before, location());
    updateHistory();
    return result;
  }

  function focusControl(selection: Selection) {
    if (viewport.overview)
      return nodeElements
        .get(selection.type)
        ?.querySelector<HTMLElement>(".node-overview");
    return (
      (selection.field &&
        fieldElements.get(`${selection.type}|${selection.field}`)) ||
      nodeElements
        .get(selection.type)
        ?.querySelector<HTMLElement>(".node-select")
    );
  }

  function showField(selection: Selection | null) {
    if (!selection?.field) return;
    const record = records.get(selection.type)!;
    const field = findField(record, selection.field);
    if (!field) return;
    let changed = false;
    if (field.reserved && !state.showReserved) {
      state.showReserved = true;
      $<HTMLInputElement>("#show-reserved").checked = true;
      changed = true;
    }
    const visible = changed
      ? nodes.fields(record, state).fields.includes(field)
      : fieldElements.has(`${record.id}|${field.id}`);
    if (!visible) {
      nodes.clearFilter(record.id);
      if (!state.expanded.includes(record.id)) state.expanded.push(record.id);
      changed = true;
    }
    if (changed) renderNodes();
  }

  function travel(direction: -1 | 1) {
    if (!state) return;
    viewport.stop();
    updateHistory();
    const destination = history.travel(direction, location());
    if (!destination) return;
    cancelExpansion();
    layout.cancel();
    quickZoomType = undefined;
    showField(destination.selection);
    showField(destination.focus);
    state.selection = destination.selection;
    focus = destination.focus;
    highlightField(null);
    nodes.updateSelection(state.selection);
    onSelectionChange();
    updateSelectionActions();
    if (focus) raiseNode(focus.type);
    stopEmphasis();
    viewport.move(destination.view);
    $("#canvas").focus({ preventScroll: true });
    updateHistory();
  }

  function highlightField(selection: Selection | null) {
    hoveredField = selection;
    edges.highlight(state?.selection, hoveredField);
  }

  function scheduleEdges(node?: GraphNode) {
    if (edgeFrame) {
      // A queued resize, structural change or a second card requires a full snapshot.
      if (movedNode !== node) movedNode = undefined;
      return;
    }
    movedNode = node;
    edgeFrame = requestAnimationFrame(() => {
      edgeFrame = 0;
      const moved = movedNode;
      if (state) {
        if (resized) layout.arrangeAutomatically();
        resized = false;
        if (moved) edges.move(moved);
        else edges.render(records, state, hoveredField);
      }
    });
  }

  function renderNodes(
    nextRecords = records,
    nextState = state,
    arrange = true,
  ) {
    cancelExpansion();
    fieldPreview.close();
    if (state !== nextState || records !== nextRecords) {
      stopEmphasis();
      viewport.stop();
      edgeNavigation.close();
      history.reset();
      focus = nextState.selection;
      hoveredField = null;
      quickZoomType = undefined;
    }
    layout.render(nextState);
    records = nextRecords;
    state = nextState;
    updateSelectionActions();
    const restoreFocus = nodes.captureFocus();
    const present = new Set(state.nodes.map((node) => node.type));
    if (focus && !present.has(focus.type)) focus = state.selection;
    updateHistory();
    edgeNavigation.close();
    nodes.render(records, state);
    $("#empty").hidden = state.nodes.length !== 0;
    $("#node-count").textContent = `${state.nodes.length} types`;
    const root = records.get(state.nodes[0]?.type ?? "")!;
    $("#workspace-title").textContent = root?.name ?? "Workspace";
    if (arrange) layout.arrangeAutomatically();
    resized = false;
    viewport.update(true);
    scheduleEdges();
    restoreFocus(state.selection);
  }

  function raiseNode(type: string) {
    if (bringToFront(state, type)) {
      nodes.updateStacking(state.zOrder);
      save();
    }
  }

  function fit(minimum = 0.15) {
    if (!state?.nodes.length) return;
    viewport.stop();
    quickZoomType = undefined;
    const area = viewport.area();
    const left = Math.min(...state.nodes.map((n) => n.x));
    const top = Math.min(...state.nodes.map((n) => n.y));
    const right = Math.max(...state.nodes.map((n) => n.x + NODE_WIDTH));
    const bottom = Math.max(
      ...state.nodes.map((n) => n.y + nodes.height(n.type)),
    );
    const zoom = clamp(
      Math.min(area.width / (right - left), area.height / (bottom - top)),
      minimum,
      1,
    );
    viewport.move({
      x: area.x + (area.width - (right - left) * zoom) / 2 - left * zoom,
      y: area.y + (area.height - (bottom - top) * zoom) / 2 - top * zoom,
      zoom,
    });
  }

  function applyPositions(positions: Map<string, Point>, placeCards = true) {
    viewport.stop();
    const anchor = state.nodes.find((n) => n.type === state.selection?.type);
    const before = anchor && { x: anchor.x, y: anchor.y };
    for (const node of state.nodes) {
      Object.assign(node, positions.get(node.type));
      if (placeCards) {
        const element = nodeElements.get(node.type)!;
        element.style.left = `${node.x}px`;
        element.style.top = `${node.y}px`;
      }
    }
    if (anchor && before) {
      const dx = (before.x - anchor.x) * state.view.zoom;
      const dy = (before.y - anchor.y) * state.view.zoom;
      state.view.x += dx;
      state.view.y += dy;
      if (drag && !drag.node) {
        drag.x += dx;
        drag.y += dy;
      }
    }
    if (placeCards) viewport.update();
  }

  function setExpansion(job: AbortController | undefined) {
    expansion = job;
    layout.setPreparing(Boolean(job));
    expandLabel.textContent = job ? "Expanding…" : "Expand all";
    updateSelectionActions();
  }

  function cancelExpansion() {
    if (!expansion) return;
    expansion.abort();
    setExpansion(undefined);
  }

  async function expandSelected() {
    viewport.stop();
    const selection = state?.selection;
    if (!selection || expansion) return;
    // Keep the displayed graph usable during preparation. expandAll appends
    // graph entries, so existing nodes can retain their measured positions.
    const proposed = {
      ...state,
      nodes: [...state.nodes],
      edges: [...state.edges],
      expanded: [...state.expanded],
      zOrder: [...state.zOrder],
    };
    if (!expandAll(proposed, records, selection.type)) return;
    const controller = new AbortController();
    const before = { ...state.view };
    const prepared = nodes.prepare(records, proposed, controller.signal);
    let heights: Map<string, number> | undefined;
    if (prepared) {
      setExpansion(controller);
      try {
        heights = await prepared;
      } catch (error) {
        if (!controller.signal.aborted) {
          console.warn("Could not expand types", error);
          onExpandError();
        }
        return;
      } finally {
        if (expansion === controller) setExpansion(undefined);
      }
      if (controller.signal.aborted) return;
    }
    const reveal =
      before.x === state.view.x &&
      before.y === state.view.y &&
      before.zoom === state.view.zoom &&
      !drag;
    state.nodes = proposed.nodes;
    state.edges = proposed.edges;
    state.expanded = proposed.expanded;
    // A keyboard focus change can raise an existing card during preparation.
    state.zOrder = state.zOrder.concat(
      proposed.zOrder.slice(state.zOrder.length),
    );
    layout.arrangeExpanded(heights);
    onTypesChange();
    if (reveal)
      revealElement(
        (selection.field &&
          fieldElements.get(`${selection.type}|${selection.field}`)) ||
          nodeElements.get(selection.type),
      );
    save();
  }

  function revealElement(element: Element | undefined, animate = false) {
    if (!element) return;
    const rect = element.getBoundingClientRect(),
      canvas = $("#canvas").getBoundingClientRect();
    const next = revealRect(state.view, viewport.area(), {
      x: (rect.left - canvas.left - state.view.x) / state.view.zoom,
      y: (rect.top - canvas.top - state.view.y) / state.view.zoom,
      width: rect.width / state.view.zoom,
      height: rect.height / state.view.zoom,
    });
    if (next.x !== state.view.x || next.y !== state.view.y) {
      if (animate) viewport.move(next);
      else {
        state.view = next;
        viewport.update();
        save();
      }
    }
  }

  function inspectField(id: string) {
    const record = state?.selection
        ? records.get(state.selection.type)
        : undefined,
      field = findField(record, id);
    if (!record || !field) return false;
    navigate(() => {
      showField({ type: record.id, field: id });
      select(record.id, id);
      if (state.view.zoom < 0.6) focusType(record.id, id);
      else revealElement(fieldElements.get(`${record.id}|${id}`), true);
    });
    return true;
  }

  function stopEmphasis() {
    emphasis?.animation.cancel();
    emphasis = undefined;
  }

  function twinkle(element: HTMLElement) {
    stopEmphasis();
    const style = getComputedStyle(element);
    const shadow = style.boxShadow;
    const halo = `${shadow === "none" ? "" : `${shadow}, `}0 0 0 4px ${style.getPropertyValue("--accent").trim()}`;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Two emphasis pulses, or a brief steady highlight with reduced motion.
    // Animate paint only so card measurements and connection endpoints stay put.
    const animation = element.animate(
      [{ boxShadow: reduced ? halo : shadow }, { boxShadow: halo }],
      {
        duration: reduced ? 1000 : 500,
        iterations: reduced ? 1 : 4,
        direction: "alternate",
        easing: "ease-in-out",
      },
    );
    emphasis = { element, animation };
    animation.onfinish = () => {
      if (emphasis?.animation === animation) emphasis = undefined;
    };
  }

  function focusType(
    id: string,
    field: string | null = null,
    highlight = true,
    activate = false,
  ) {
    showField({ type: id, field });
    const card = nodeElements.get(id);
    const node = state.nodes.find((node) => node.type === id);
    if (!card || !node) return;
    const row = field ? fieldElements.get(`${id}|${field}`) : undefined;
    raiseNode(id);
    focus = { type: id, field };
    quickZoomType = undefined;
    const view = focusRect(state.view, viewport.area(), {
      x: node.x + (row ? card.clientLeft + row.offsetLeft : 0),
      y: node.y + (row ? card.clientTop + fieldTop(row) : 0),
      width: row?.offsetWidth ?? card.offsetWidth,
      height: row?.offsetHeight ?? card.offsetHeight,
    });
    stopEmphasis();
    viewport.move(view, () => {
      if (highlight) twinkle(card);
      if (activate)
        focusControl({ type: id, field })?.focus({ preventScroll: true });
    });
    layout.trackFocus({ type: id, field });
    save();
  }

  function zoomToNode(type: string) {
    const node = state.nodes.find((n) => n.type === type);
    if (!node) return;
    raiseNode(type);
    const x =
      Math.max(16, ($("#canvas").clientWidth - NODE_WIDTH) / 2) - node.x;
    const area = viewport.area();
    const y =
      area.y +
      Math.max(0, (area.height - nodeElements.get(type)!.offsetHeight) / 2) -
      node.y;
    focus = { type, field: null };
    viewport.move({ x, y, zoom: 1 });
  }

  function resetZoom() {
    if (!state) return;
    viewport.stop();
    quickZoomType = undefined;
    const type = state.selection?.type ?? state.nodes[0]?.type;
    if (type) zoomToNode(type);
    else {
      state.view.zoom = 1;
      viewport.update();
      save();
    }
  }

  function quickZoom(type: string) {
    navigate(() => {
      if (quickZoomType === type && state.view.zoom === 1) fit();
      else {
        select(type);
        zoomToNode(type);
        quickZoomType = type;
      }
    });
  }

  function placeAddedNode(
    type: string,
    source?: Selection,
    side: "left" | "right" = "right",
  ) {
    if (state.autoArrange && state.layoutMethod === "standard") return;
    const node = state.nodes.find((n) => n.type === type)!;
    const element = nodeElements.get(type)!;
    const size = { width: NODE_WIDTH, height: nodes.height(type) };
    const area = viewport.area();
    const world = {
      x: (area.x - state.view.x) / state.view.zoom,
      y: (area.y - state.view.y) / state.view.zoom,
      width: area.width / state.view.zoom,
      height: area.height / state.view.zoom,
    };
    const field =
      state.selection?.type === type && state.selection.field
        ? fieldElements.get(`${type}|${state.selection.field}`)
        : undefined;
    const focus = {
      x: 0,
      y: field ? fieldTop(field) : 0,
      width: NODE_WIDTH,
      height: field?.offsetHeight ?? size.height,
    };
    const parent = source && state.nodes.find((n) => n.type === source.type);
    const preferred = parent
      ? {
          x: parent.x + (side === "left" ? -NODE_WIDTH - 80 : NODE_WIDTH + 80),
          y:
            parent.y +
            (side === "left"
              ? nodes.headerHeight(parent.type) / 2 - focus.y - focus.height / 2
              : (source?.field
                  ? (nodes.fieldCenter(source.type, source.field) ?? 0)
                  : 0) -
                nodes.headerHeight(type) / 2),
        }
      : {
          x: world.x + Math.max(0, (world.width - size.width) / 2),
          y: world.y + Math.max(0, (world.height - focus.height) / 2) - focus.y,
        };
    Object.assign(
      node,
      placeNode(
        size,
        state.nodes
          .filter((n) => n !== node)
          .map((n) => ({
            x: n.x,
            y: n.y,
            width: NODE_WIDTH,
            height: nodes.height(n.type),
          })),
        world,
        preferred,
        focus,
      ),
    );
    element.style.left = `${node.x}px`;
    element.style.top = `${node.y}px`;
    scheduleEdges();
  }

  function expand(
    type: string,
    field: string | null,
    activate = false,
    choice?: string,
  ) {
    const count = state.nodes.length;
    const edgeCount = state.edges.length;
    const previousTarget = state.edges.find(
      (e) => e.from === type && e.field === field,
    )?.to;
    if (!expandField(state, records, type, field, choice)) return false;
    const target = choice ?? findField(records.get(type), field)!.target!;
    if (
      state.nodes.length !== count ||
      state.edges.length !== edgeCount ||
      previousTarget !== target
    ) {
      renderNodes();
      if (state.nodes.length > count) placeAddedNode(target, { type, field });
      onTypesChange();
    }
    focusType(target, null, true, activate);
    save();
    return true;
  }

  function openReference(type: string, field: string) {
    const target = state.selection?.type;
    const existing = state.nodes.some((node) => node.type === type);
    if (!target || !openTypeReference(state, records, target, type, field))
      return;
    $<HTMLInputElement>("#show-reserved").checked = state.showReserved;
    renderNodes();
    if (!existing) placeAddedNode(type, { type: target, field: null }, "left");
    select(type, field);
    onTypesChange();
    focusType(type, field, true, true);
    save();
  }

  function updateSelectionActions() {
    expandButton.disabled = !state.selection || Boolean(expansion);
    $<HTMLButtonElement>("#remove-branch").disabled = !state.selection;
  }

  function select(type: string, field: string | null = null) {
    cancelExpansion();
    if (emphasis && emphasis.element.dataset.node !== type) stopEmphasis();
    hoveredField = null;
    layout.trackFocus(null);
    state.selection = { type, field };
    focus = { type, field };
    if (quickZoomType !== type) quickZoomType = undefined;
    updateSelectionActions();
    raiseNode(type);
    nodes.updateSelection(state.selection);
    onSelectionChange();
    edges.highlight(state?.selection, hoveredField);
    save();
  }

  $("#nodes").addEventListener("click", (event) => {
    const title = closest(event, "[data-select-node], [data-overview-node]");
    if (title) {
      navigate(() =>
        select((title.dataset.selectNode ?? title.dataset.overviewNode)!),
      );
      return;
    }
    const remove = closest(event, "[data-remove]");
    if (remove) {
      onRemove(remove.dataset.remove!);
      return;
    }
    const more = closest(event, "[data-more]");
    if (more) {
      const id = more.dataset.more!;
      nodes.setFilter(id, { ...nodes.getFilter(id), limit: undefined });
      state.expanded =
        more.dataset.collapse === "true"
          ? state.expanded.filter((v) => v !== id)
          : [...new Set([...state.expanded, id])];
      renderNodes();
      save();
      return;
    }
    const next = closest(event, "[data-next-fields]");
    if (next) {
      const id = next.dataset.nextFields!;
      nodes.setFilter(id, {
        ...nodes.getFilter(id),
        limit: Number(next.dataset.limit),
      });
      renderNodes();
      return;
    }
    const row = closest(event, "[data-field]");
    if (row) {
      const type = row.dataset.owner!,
        id = row.dataset.field!;
      navigate(() => {
        select(type, id);
        // Repeated expansion reuses the existing node, including cycles.
        expand(type, id, event.detail === 0);
      });
    }
  });
  $("#nodes").addEventListener("input", (event) => {
    const control = closest(
      event,
      "[data-field-query], [data-linked-only]",
    ) as HTMLInputElement | null;
    if (!control) return;
    const id = (control.dataset.fieldQuery ?? control.dataset.linkedOnly)!;
    const filter = nodes.getFilter(id);
    nodes.setFilter(id, {
      ...filter,
      limit: 25,
      ...(control.dataset.fieldQuery
        ? { query: control.value }
        : { linkedOnly: control.checked }),
    });
    viewport.stop();
    renderNodes(records, state, false);
    layout.keepPositions();
  });
  $("#nodes").addEventListener("pointerover", (event) => {
    const row = closest(event, "[data-owner][data-field]");
    highlightField(
      row ? { type: row.dataset.owner!, field: row.dataset.field! } : null,
    );
  });
  $("#nodes").addEventListener("pointerleave", () => {
    highlightField(null);
  });

  $("#focus-back").addEventListener("click", () => travel(-1));
  $("#focus-forward").addEventListener("click", () => travel(1));
  $("#fit").addEventListener("click", () => navigate(() => fit()));
  expandButton.addEventListener("click", expandSelected);
  $("#remove-branch").addEventListener("click", () => {
    if (!state?.selection) return;
    viewport.stop();
    layout.cancel();
    onRemove(state.selection.type, true);
    $("#canvas").focus({ preventScroll: true });
  });
  $("#zoom-reset").addEventListener("click", () => navigate(resetZoom));
  const viewport = createCanvasViewport({
    getState: () => state,
    nodeElements,
    save,
    beforeDraw: fieldPreview.close,
    beforeMove: edgeNavigation.close,
    onEdgeViewport: edges.setViewport,
    onZoom: () => {
      quickZoomType = undefined;
    },
  });

  let drag: Drag | null;
  $("#canvas").addEventListener("pointerdown", (event) => {
    if (!state || drag || event.button !== 0) return;
    stopEmphasis();
    clickedHeader = undefined;
    clickedEdge = null;
    edgeNavigation.close();
    const card = closest(event, "[data-node]");
    if (card) raiseNode(card.dataset.node!);
    const title = closest<HTMLButtonElement>(
      event,
      "[data-select-node], [data-overview-node]",
    );
    if (closest(event, "button") && !title) return;
    const header = closest(event, "[data-drag]");
    if (!header && closest(event, ".struct-node")) return;
    if (header) navigate(() => select(header.dataset.drag!));
    const node =
      header && state.nodes.find((n) => n.type === header.dataset.drag!);
    if (node) layout.cancel();
    drag = {
      pointer: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      node,
      x: node?.x ?? state.view.x,
      y: node?.y ?? state.view.y,
      moved: false,
      edge: closest<SVGElement>(event, ".edge"),
    };
    // Capture on the canvas so releasing a drag never clicks a control below it.
    $("#canvas").setPointerCapture(event.pointerId);
    (title ?? $("#canvas")).focus({ preventScroll: true });
    event.preventDefault();
  });
  $("#canvas").addEventListener("pointermove", (event) => {
    if (!drag || event.pointerId !== drag.pointer) return;
    const dx = event.clientX - drag.startX,
      dy = event.clientY - drag.startY;
    if (!drag.moved) {
      if (Math.hypot(dx, dy) < 4) return;
      drag.moved = true;
      quickZoomType = undefined;
      $("#canvas").classList.add("dragging");
      $("#canvas").focus({ preventScroll: true });
    }
    if (drag.node) {
      drag.node.x = drag.x + dx / state.view.zoom;
      drag.node.y = drag.y + dy / state.view.zoom;
      const el = nodeElements.get(drag.node.type)!;
      el.style.left = `${drag.node.x}px`;
      el.style.top = `${drag.node.y}px`;
      scheduleEdges(drag.node);
    } else {
      state.view.x = drag.x + dx;
      state.view.y = drag.y + dy;
      viewport.schedulePaint();
    }
  });
  function endDrag(event: PointerEvent) {
    if (drag && event.pointerId === drag.pointer) {
      const completed = drag;
      drag = null;
      $("#canvas").classList.remove("dragging");
      save();
      if (event.type === "pointerup" && !completed.moved) {
        clickedHeader = completed.node?.type;
        clickedEdge = completed.edge;
      }
    }
  }
  $("#canvas").addEventListener("pointerup", endDrag);
  $("#canvas").addEventListener("pointercancel", endDrag);
  $("#canvas").addEventListener("lostpointercapture", endDrag);
  $("#canvas").addEventListener("click", (event) => {
    if (!clickedEdge) return;
    edgeNavigation.open(clickedEdge, { x: event.clientX, y: event.clientY });
    clickedEdge = null;
  });
  $("#canvas").addEventListener("dblclick", (event) => {
    if (
      clickedHeader &&
      (event.target === $("#canvas") || closest(event, "[data-drag]"))
    ) {
      event.preventDefault();
      quickZoom(clickedHeader);
    }
  });
  $("#nodes").addEventListener("focusin", (event) => {
    if (!state) return;
    const card = closest(event, "[data-node]");
    if (card) raiseNode(card.dataset.node!);
    if (
      !viewport.canRevealFocus ||
      !(event.target instanceof Element) ||
      !event.target.matches(":focus-visible")
    )
      return;
    revealElement(event.target);
  });

  function handleKeydown(event: KeyboardEvent) {
    if (event.key.toLowerCase() === "f") navigate(() => fit());
    else if (event.key.toLowerCase() === "a") layout.arrange();
    else if (event.key === "0") navigate(resetZoom);
    else if (event.key.toLowerCase() === "z" && state?.selection)
      quickZoom(state.selection.type);
    else if (
      state &&
      event.target === $("#canvas") &&
      ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)
    ) {
      event.preventDefault();
      const step = event.shiftKey ? 120 : 40;
      state.view.x +=
        event.key === "ArrowLeft"
          ? step
          : event.key === "ArrowRight"
            ? -step
            : 0;
      state.view.y +=
        event.key === "ArrowUp" ? step : event.key === "ArrowDown" ? -step : 0;
      viewport.update();
      save();
    } else if (state && event.key === "Enter" && !closest(event, "button,a")) {
      if (state.selection)
        navigate(() =>
          expand(state.selection!.type, state.selection!.field, true),
        );
    }
  }

  return {
    render: renderNodes,
    updateView() {
      viewport.resize();
      if (state) scheduleEdges();
    },
    placeAddedNode,
    focusType,
    navigate,
    select,
    expand,
    openReference: (type: string, field: string) =>
      navigate(() => openReference(type, field)),
    openReferencePath: (path: EmbeddingStep[]) =>
      navigate(() => {
        for (const step of path) openReference(step.owner, step.field);
      }),
    inspectField,
    handleKeydown,
    handleHistoryKeydown(event: KeyboardEvent) {
      if (edgeNavigation.isOpen()) return true;
      if (
        !state ||
        !event.altKey ||
        event.ctrlKey ||
        event.metaKey ||
        !["ArrowLeft", "ArrowRight"].includes(event.key)
      )
        return false;
      event.preventDefault();
      travel(event.key === "ArrowLeft" ? -1 : 1);
      return true;
    },
    highlightField,
    resetArrangement() {
      cancelExpansion();
      fieldPreview.close();
      stopEmphasis();
      viewport.stop();
      edgeNavigation.close();
      history.reset();
      quickZoomType = undefined;
      layout.reset();
    },
  };
}
