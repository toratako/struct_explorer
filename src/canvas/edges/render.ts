import type {
  Edge,
  GraphNode,
  Point,
  RecordMap,
  Selection,
  Workspace,
} from "../../types.ts";
import { findField } from "../../catalog/lookup.ts";
import { createRoutingScene } from "../routing/scene.ts";
import { BULK_EDGE_COUNT, createRoutingClient } from "../routing/client.ts";
import { $ } from "../../ui/dom.ts";
import {
  contains,
  visiblePath,
  type DrawnPath,
  type Bounds,
} from "../routing/svg.ts";
import type { createCanvasNodes } from "../cards/render.ts";

interface PaintedEdge {
  element: SVGGElement;
  drawing: DrawnPath;
  visible: string;
  endSide: number;
  startVisible?: boolean;
  endVisible?: boolean;
}

// Own routing and SVG caches; the canvas owns the node and field elements.
export function createCanvasEdges(nodes: ReturnType<typeof createCanvasNodes>) {
  const { nodeElements, fieldElements } = nodes;
  let records: RecordMap;
  let graph: ReturnType<typeof createRoutingScene>;
  const edgeElements = new Map<string, PaintedEdge>();
  let clip: Bounds | undefined;
  let restoreFullPaths = false;
  const router = createRoutingClient();
  let painting:
    { state: "idle" | "interrupted" } | { state: "scheduled"; frame: number } =
    { state: "idle" };
  const world = $<SVGGElement>("#edge-world");
  const edges = $<SVGSVGElement>("#edges");
  const template = document.createElementNS("http://www.w3.org/2000/svg", "g");
  template.classList.add("edge");
  template.setAttribute("tabindex", "0");
  template.setAttribute("role", "button");
  template.setAttribute("aria-haspopup", "dialog");
  template.setAttribute("aria-controls", "edge-navigation");
  template.setAttribute("aria-expanded", "false");
  template.innerHTML =
    '<path class="edge-halo"/><path class="edge-line"/><circle class="edge-port" r="3"/><path class="edge-line"/><path class="edge-hover"/><path class="edge-hit"/>';
  const shapes = document.createDocumentFragment();
  shapes.append(...template.childNodes);
  let active = new Set<SVGGElement>();
  let hovered = new Set<SVGGElement>();
  let highlightedRow: HTMLButtonElement | undefined;
  let highlightedTarget: HTMLElement | undefined;
  let lastSelected: Selection | null | undefined;
  let lastHovered: Selection | null = null;

  function render(
    nextRecords: RecordMap,
    state: Workspace,
    hoveredField: Selection | null,
  ) {
    if (records !== nextRecords) {
      router.clear();
      world.replaceChildren();
      edgeElements.clear();
      active.clear();
      hovered.clear();
    }
    records = nextRecords;
    graph = createRoutingScene(state, nodes);
    const links = graph.scene.connections;
    highlight(state.selection, hoveredField);
    router.request(graph.scene, paint, () => {
      invalidate();
      const targets = new Map(links.map(({ key, target }) => [key, target]));
      for (const [key, { element }] of edgeElements) {
        if (targets.get(key) === element.dataset.to) continue;
        removeEdge(key, element);
      }
    });

    // A large graph can become small in one removal or dataset switch.
    // Restore full paths only after the old SVG groups have been discarded.
    if (restoreFullPaths) {
      restoreFullPaths = false;
      for (const edge of edgeElements.values()) paintPath(edge);
    }
  }

  function invalidate() {
    if (painting.state === "scheduled") {
      cancelAnimationFrame(painting.frame);
      painting = { state: "interrupted" };
    }
    if (graph.scene.connections.length >= BULK_EDGE_COUNT)
      edges.setAttribute("aria-busy", "true");
  }

  function move(node: GraphNode) {
    const edits = graph.move(node);
    if (edits) router.move(graph.scene, edits, paint, invalidate);
  }

  function paint(paths: DrawnPath[], changes?: number[]) {
    // A worker that fails mid-paint is replaced without a call to invalidate.
    if (painting.state === "scheduled") cancelAnimationFrame(painting.frame);
    if (painting.state !== "idle") changes = undefined;
    const count = changes?.length ?? paths.length;
    let i = 0;
    function batch() {
      const layers = {
        normal: document.createDocumentFragment(),
        active: document.createDocumentFragment(),
        hovered: document.createDocumentFragment(),
      };
      const start = performance.now();
      while (i < count) {
        const index = changes?.[i] ?? i;
        const link = graph.scene.connections[index];
        drawEdge(
          link.key,
          graph.fields[index].edge,
          link.end.side,
          paths[index],
          layers,
        );
        i++;
        if (
          paths.length >= BULK_EDGE_COUNT &&
          i % 16 === 0 &&
          performance.now() - start >= 5
        )
          break;
      }
      // Insert only this batch below the existing highlighted lines. Moving
      // the whole selected fan each frame also disturbs keyboard focus.
      if (layers.normal.firstChild)
        world.insertBefore(
          layers.normal,
          active.size || hovered.size
            ? world.querySelector(".active,.hovered")
            : null,
        );
      if (layers.active.firstChild)
        world.insertBefore(
          layers.active,
          hovered.size ? world.querySelector(".hovered") : null,
        );
      if (layers.hovered.firstChild) world.append(layers.hovered);
      world.classList.toggle("has-highlight", active.size + hovered.size > 0);
      if (i < count)
        painting = {
          state: "scheduled",
          frame: requestAnimationFrame(batch),
        };
      else {
        painting = { state: "idle" };
        edges.removeAttribute("aria-busy");
      }
    }
    batch();
  }

  function removeEdge(key: string, element: SVGGElement) {
    element.remove();
    edgeElements.delete(key);
    active.delete(element);
    hovered.delete(element);
  }

  function matches(selection: Selection | null | undefined, edge: Edge) {
    return Boolean(
      selection &&
      (selection.field
        ? selection.type === edge.from && selection.field === edge.field
        : selection.type === edge.from || selection.type === edge.to),
    );
  }

  function drawEdge(
    key: string,
    edge: Edge,
    endSide: number,
    drawing: DrawnPath,
    layers: Record<"normal" | "active" | "hovered", DocumentFragment>,
  ) {
    const cached = edgeElements.get(key);
    if (!drawing.d) {
      if (cached) removeEdge(key, cached.element);
      return;
    }
    if (cached?.drawing.d === drawing.d) return;
    const element =
      cached?.element ?? (template.cloneNode(false) as SVGGElement);
    if (!cached) {
      const selected = matches(lastSelected, edge);
      const over = matches(lastHovered, edge);
      if (selected) {
        active.add(element);
        element.classList.add("active");
      }
      if (over) {
        hovered.add(element);
        element.classList.add("hovered");
      }
      layers[over ? "hovered" : selected ? "active" : "normal"].append(element);
      const source = records.get(edge.from)!;
      const target = records.get(edge.to)!;
      const field = findField(source, edge.field)!;
      element.classList.toggle("pointer", field.relation === "pointer");
      element.dataset.from = edge.from;
      element.dataset.field = edge.field;
      element.dataset.to = edge.to;
      element.dataset.sourceTypeName = source.name;
      element.dataset.sourceFieldName = field.name;
      element.dataset.sourceName = `${source.name}.${field.name}`;
      element.dataset.sourceKind = source.kind;
      element.dataset.targetName = target.name;
      element.dataset.targetKind = target.kind;
      element.setAttribute(
        "aria-label",
        `Connection from ${element.dataset.sourceName} to ${target.name}`,
      );
    }
    const painted = { element, drawing, visible: "", endSide };
    edgeElements.set(key, painted);
    paintPath(painted, true);
  }

  function paintPath(edge: PaintedEdge, changed = false) {
    const { element, drawing } = edge;
    const d = visiblePath(drawing, clip);
    if (!d) {
      // The labelled, focusable SVG group keeps its place in keyboard order.
      // Distant paths and ports need no layout or raster work.
      if (changed || edge.visible) element.replaceChildren();
      edge.visible = "";
      return;
    }
    if (!element.firstChild) {
      element.append(shapes.cloneNode(true));
      changed = true;
    }
    const start = drawing.points[0],
      end = drawing.points.at(-1)!;
    // A line can cross the viewport with its endpoints thousands of screens
    // away. Leaving either marker there expands even the clipped group's bounds.
    const startVisible = markerVisible(start),
      endVisible = markerVisible(end);
    if (changed || startVisible !== edge.startVisible) {
      const circle = element.children[2];
      circle.setAttribute("display", startVisible ? "inline" : "none");
      if (startVisible) {
        circle.setAttribute("cx", String(start.x));
        circle.setAttribute("cy", String(start.y));
      }
      edge.startVisible = startVisible;
    }
    if (changed || endVisible !== edge.endVisible) {
      const arrow = element.children[3];
      arrow.setAttribute("display", endVisible ? "inline" : "none");
      if (endVisible) {
        const tip = end.x + edge.endSide * 7;
        arrow.setAttribute(
          "d",
          `M${tip},${end.y - 4} L${end.x},${end.y} L${tip},${end.y + 4}`,
        );
      }
      edge.endVisible = endVisible;
    }
    if (d === edge.visible && !changed) return;
    edge.visible = d;
    for (const index of [0, 1, 4, 5])
      element.children[index].setAttribute("d", d);
  }

  function markerVisible({ x, y }: Point) {
    return (
      !clip ||
      (x >= clip.left - 8 &&
        x <= clip.right + 8 &&
        y >= clip.top - 8 &&
        y <= clip.bottom + 8)
    );
  }

  function setViewport(bounds: Bounds | undefined) {
    if (bounds) {
      restoreFullPaths = false;
      const width = bounds.right - bounds.left,
        height = bounds.bottom - bounds.top;
      if (
        clip &&
        contains(clip, bounds) &&
        clip.right - clip.left <= 3 * width &&
        clip.bottom - clip.top <= 3 * height
      )
        return;
      // Allow the SVG buffer to move before another clip pass, and keep line
      // caps outside the painted surface even for non-scaling hit strokes.
      clip = {
        left: bounds.left - width / 4,
        right: bounds.right + width / 4,
        top: bounds.top - height / 4,
        bottom: bounds.bottom + height / 4,
      };
    } else {
      if (!clip) return;
      clip = undefined;
      restoreFullPaths = true;
      return;
    }
    for (const edge of edgeElements.values()) paintPath(edge);
  }

  function highlight(
    selected: Selection | null | undefined,
    hoveredField: Selection | null,
  ) {
    const row = hoveredField
      ? fieldElements.get(`${hoveredField.type}|${hoveredField.field}`)
      : undefined;
    if (row !== highlightedRow) {
      highlightedRow?.classList.remove("highlighted");
      row?.classList.add("highlighted");
      highlightedRow = row;
    }
    const targetId =
      hoveredField &&
      findField(records?.get(hoveredField.type), hoveredField.field)?.target;
    const target = targetId ? nodeElements.get(targetId) : undefined;
    if (target !== highlightedTarget) {
      highlightedTarget?.classList.remove("hovered-target");
      target?.classList.add("hovered-target");
      highlightedTarget = target;
    }
    const same = (
      a: Selection | null | undefined,
      b: Selection | null | undefined,
    ) => a?.type === b?.type && a?.field === b?.field;
    const updateActive = !same(selected, lastSelected);
    const updateHover = !same(hoveredField, lastHovered);
    if (!updateActive && !updateHover) return;
    lastSelected = selected;
    lastHovered = hoveredField;
    const previousHover = hovered;
    if (updateActive) active = updateMatches("active", active, selected);
    if (updateHover) hovered = updateMatches("hovered", hovered, hoveredField);
    world.classList.toggle("has-highlight", active.size + hovered.size > 0);
    // A pointer crossing field rows only changes which line is drawn on top.
    // Leave the selected type's other connections and any focused SVG in place.
    if (!updateActive) {
      for (const edge of previousHover) {
        if (
          !active.has(edge) &&
          !hovered.has(edge) &&
          active.size &&
          edge !== document.activeElement
        ) {
          world.insertBefore(edge, world.querySelector(".edge.active"));
        }
      }
      for (const edge of hovered)
        if (edge !== world.lastElementChild && edge !== document.activeElement)
          world.append(edge);
      return;
    }
    const raised = [...active]
      .filter((edge) => !hovered.has(edge))
      .concat([...hovered]);
    let sibling = world.lastElementChild;
    let ordered = true;
    for (let i = raised.length - 1; i >= 0; i--) {
      if (raised[i] !== sibling) {
        ordered = false;
        break;
      }
      sibling = sibling.previousElementSibling;
    }
    if (!ordered && !raised.includes(document.activeElement as SVGGElement))
      world.append(...raised);
  }

  function updateMatches(
    className: string,
    previous: Set<SVGGElement>,
    selection: Selection | null | undefined,
  ) {
    const next = new Set<SVGGElement>();
    if (selection?.field) {
      const edge = edgeElements.get(`${selection.type}|${selection.field}`);
      if (edge) next.add(edge.element);
    } else if (selection) {
      for (const { element } of edgeElements.values())
        if (
          element.dataset.from === selection.type ||
          element.dataset.to === selection.type
        )
          next.add(element);
    }
    for (const edge of previous)
      if (!next.has(edge)) edge.classList.remove(className);
    for (const edge of next)
      if (!previous.has(edge)) edge.classList.add(className);
    return next;
  }

  return { render, move, highlight, setViewport };
}
