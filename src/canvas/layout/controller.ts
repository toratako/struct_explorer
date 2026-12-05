import type { Point, Selection, View, Workspace } from "../../types.ts";
import { NODE_WIDTH } from "../../workspace/graph.ts";
import { layoutNodes } from "./standard.ts";
import { createLayoutClient } from "./client.ts";
import LayoutWorker from "elkjs/lib/elk-worker.min.js?worker";
import { isLayoutMethod, layoutMethods, type LayoutMethod } from "./methods.ts";
import { h } from "../../ui/format.ts";
import { $, closest } from "../../ui/dom.ts";

interface CanvasLayoutOptions {
  nodeHeight: (type: string) => number;
  save: () => void;
  renderNodes: (arrange?: boolean) => void;
  applyPositions: (positions: Map<string, Point>, placeCards?: boolean) => void;
  fit: () => void;
  focusType: (type: string, field: string | null) => void;
  scheduleEdges: () => void;
  isDragging: () => boolean;
  onLayoutError: () => void;
}
interface ArrangementUndo {
  dataset: string;
  positions: Map<string, Point>;
  view: View;
  method: LayoutMethod;
}

// Own layout requests, cancellation, undo and controls for the current workspace.
// The canvas applies positions so selection anchoring and active panning stay in sync.
export function createCanvasLayout({
  nodeHeight,
  save,
  renderNodes,
  applyPositions,
  fit,
  focusType,
  scheduleEdges,
  isDragging,
  onLayoutError,
}: CanvasLayoutOptions) {
  let state: Workspace;
  let arrangementUndo: ArrangementUndo | null = null;
  let layoutSignature = "";
  const layoutClient = createLayoutClient(() => new LayoutWorker());
  let layoutJob = 0;
  let layoutBusy = false;
  let preparing = false;
  let layoutUndoMethod: LayoutMethod | undefined;
  let layoutFocus: { selection: Selection; view: View } | null = null;
  $("#layout-options").innerHTML = Object.entries(layoutMethods)
    .map(
      ([value, label]) =>
        `<label><input type="radio" name="layout-method" value="${value}" />${h(label)}</label>`,
    )
    .join("");

  function render(nextState: Workspace) {
    if (state !== nextState) {
      cancelLayout();
      layoutSignature = "";
    }
    state = nextState;
    if (
      arrangementUndo &&
      (arrangementUndo.dataset !== state.dataset ||
        arrangementUndo.positions.size !== state.nodes.length ||
        state.nodes.some((n) => !arrangementUndo!.positions.has(n.type)))
    )
      arrangementUndo = null;
    $("#undo-layout").hidden = !arrangementUndo;
    $<HTMLButtonElement>("#arrange").disabled =
      layoutBusy || state.nodes.length === 0;
    $<HTMLInputElement>("#auto-arrange").checked = state.autoArrange;
    updateLayoutMethod();
  }

  function arrangeCanvas() {
    if (!state?.nodes.length) return;
    applyLayout(measuredHeights(), { remember: true, fitView: true });
  }

  function measuredHeights() {
    return new Map(state.nodes.map((n) => [n.type, nodeHeight(n.type)]));
  }

  function standardPositions(heights: Map<string, number>) {
    return layoutNodes(
      state.nodes,
      state.edges,
      heights,
      $("#canvas").clientWidth / Math.max(1, $("#canvas").clientHeight),
    );
  }

  function layoutGeometry(heights: Map<string, number>) {
    return JSON.stringify([state.layoutMethod, [...heights], state.edges]);
  }

  function updateBusy() {
    $("#canvas").setAttribute("aria-busy", String(layoutBusy || preparing));
  }

  function setLayoutBusy(busy: boolean) {
    layoutBusy = busy;
    updateBusy();
    $("#arrange").textContent = busy ? "Arranging…" : "Auto-arrange";
    $<HTMLButtonElement>("#arrange").disabled = busy || !state?.nodes.length;
  }

  function cancelLayout() {
    layoutJob++;
    layoutClient.cancel();
    layoutFocus = null;
    layoutUndoMethod = undefined;
    setLayoutBusy(false);
  }

  function applyLayout(
    heights: Map<string, number>,
    options: {
      remember?: boolean;
      fitView?: boolean;
      previousMethod?: LayoutMethod;
      geometry?: string;
    } = {},
  ) {
    const job = ++layoutJob,
      workspace = state;
    const view = { ...state.view };
    const method = state.layoutMethod;
    const previousMethod = layoutUndoMethod ?? options.previousMethod ?? method;
    layoutUndoMethod = options.remember ? previousMethod : undefined;
    layoutFocus = null;
    const sameView = (a: View, b: View) =>
      a.x === b.x && a.y === b.y && a.zoom === b.zoom;
    function complete(positions: Map<string, Point>) {
      const fitView =
        options.fitView && !isDragging() && sameView(view, state.view);
      const focus =
        layoutFocus && !isDragging() && sameView(layoutFocus.view, state.view)
          ? layoutFocus.selection
          : null;
      setLayoutBusy(false);
      if (options.remember) {
        arrangementUndo = {
          dataset: state.dataset,
          positions: new Map(
            state.nodes.map((n) => [n.type, { x: n.x, y: n.y }]),
          ),
          view: { ...state.view },
          method: previousMethod,
        };
        $("#undo-layout").hidden = false;
      }
      applyPositions(positions);
      if (fitView) fit();
      else if (focus) focusType(focus.type, focus.field);
      scheduleEdges();
      save();
    }
    if (method === "standard") {
      layoutClient.cancel();
      complete(standardPositions(heights));
      layoutUndoMethod = undefined;
      return;
    }
    const geometry = options.geometry ?? layoutGeometry(heights);
    setLayoutBusy(true);
    layoutClient
      .layout({
        method,
        nodes: state.nodes.map((n) => ({
          id: n.type,
          width: NODE_WIDTH,
          height: heights.get(n.type)!,
        })),
        edges: state.edges.map(({ from, to }) => ({ from, to })),
        aspectRatio:
          $("#canvas").clientWidth / Math.max(1, $("#canvas").clientHeight),
      })
      .then((positions) => {
        if (
          job === layoutJob &&
          state === workspace &&
          geometry === layoutGeometry(measuredHeights())
        )
          complete(positions);
      })
      .catch((error: unknown) => {
        if (
          job === layoutJob &&
          !(error instanceof Error && error.name === "AbortError")
        ) {
          console.warn("Layout failed", error);
          onLayoutError();
        }
      })
      .finally(() => {
        if (job === layoutJob) {
          layoutUndoMethod = undefined;
          layoutFocus = null;
          setLayoutBusy(false);
        }
      });
  }

  function updateLayoutMethod() {
    for (const radio of document.querySelectorAll<HTMLInputElement>(
      '[name="layout-method"]',
    ))
      radio.checked = radio.value === state.layoutMethod;
    $("#layout-menu summary").setAttribute(
      "title",
      `Layout method (${layoutMethods[state.layoutMethod]})`,
    );
  }

  function arrangeAutomatically() {
    if (!state.autoArrange) return;
    const heights = measuredHeights();
    const signature = layoutGeometry(heights);
    if (signature === layoutSignature) return;
    layoutSignature = signature;
    arrangementUndo = null;
    $("#undo-layout").hidden = true;
    applyLayout(heights, { geometry: signature });
    save();
  }

  function arrangeExpanded(heights?: Map<string, number>) {
    cancelLayout();
    arrangementUndo = null;
    if (heights) {
      // Parked cards are already measured. Publish them directly at their
      // final coordinates instead of laying them all out at the origin.
      applyPositions(standardPositions(heights), false);
      renderNodes(false);
    } else {
      renderNodes(false);
      heights = measuredHeights();
      applyPositions(standardPositions(heights));
    }
    layoutSignature = layoutGeometry(heights);
    if (state.layoutMethod !== "standard")
      applyLayout(heights, { geometry: layoutSignature });
  }

  function undoArrangement() {
    if (!arrangementUndo) return;
    cancelLayout();
    for (const node of state.nodes)
      Object.assign(node, arrangementUndo.positions.get(node.type));
    state.view = { ...arrangementUndo.view };
    state.layoutMethod = arrangementUndo.method;
    layoutSignature = layoutGeometry(measuredHeights());
    arrangementUndo = null;
    renderNodes();
    save();
  }

  $("#layout-options").addEventListener("change", (event) => {
    if (
      !state ||
      !(event.target instanceof HTMLInputElement) ||
      !isLayoutMethod(event.target.value)
    )
      return;
    const previousMethod = state.layoutMethod;
    state.layoutMethod = event.target.value;
    updateLayoutMethod();
    $<HTMLDetailsElement>("#layout-menu").open = false;
    $("#layout-menu summary").focus({ preventScroll: true });
    const heights = measuredHeights();
    layoutSignature = layoutGeometry(heights);
    if (state.nodes.length)
      applyLayout(heights, {
        remember: true,
        previousMethod,
        geometry: layoutSignature,
      });
    save();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!closest(event, "#layout-menu"))
      $<HTMLDetailsElement>("#layout-menu").open = false;
  });
  $<HTMLInputElement>("#auto-arrange").addEventListener("change", () => {
    if (!state) return;
    state.autoArrange = $<HTMLInputElement>("#auto-arrange").checked;
    if (!state.autoArrange) cancelLayout();
    layoutSignature = "";
    arrangeAutomatically();
    scheduleEdges();
    save();
  });
  $<HTMLButtonElement>("#arrange").addEventListener("click", arrangeCanvas);
  $("#undo-layout").addEventListener("click", undoArrangement);

  return {
    render,
    arrange: arrangeCanvas,
    arrangeAutomatically,
    arrangeExpanded,
    keepPositions() {
      cancelLayout();
      // Accept a local content resize so its later ResizeObserver delivery
      // does not treat the new height as a reason to arrange the graph.
      layoutSignature = layoutGeometry(measuredHeights());
    },
    setPreparing(value: boolean) {
      preparing = value;
      updateBusy();
    },
    cancel: cancelLayout,
    trackFocus(selection: Selection | null) {
      if (!selection) layoutFocus = null;
      else if (layoutBusy) layoutFocus = { selection, view: { ...state.view } };
    },
    reset() {
      cancelLayout();
      arrangementUndo = null;
      layoutSignature = "";
    },
  };
}
