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
interface LayoutRun {
  undoMethod?: LayoutMethod;
  focus?: { selection: Selection; view: View };
}

const sameView = (a: View, b: View) =>
  a.x === b.x && a.y === b.y && a.zoom === b.zoom;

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
  let run: LayoutRun | undefined;
  let preparing = false;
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
      setUndo(null);
    updateArrangeButton();
    $<HTMLInputElement>("#auto-arrange").checked = state.autoArrange;
    updateLayoutMethod();
  }

  function arrangeCanvas() {
    if (!state?.nodes.length) return;
    applyLayout(measuredHeights(), {
      undoMethod: state.layoutMethod,
      fitView: true,
    });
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
    $("#canvas").setAttribute("aria-busy", String(Boolean(run) || preparing));
  }

  function updateArrangeButton() {
    $<HTMLButtonElement>("#arrange").disabled =
      Boolean(run) || !state?.nodes.length;
  }

  function setRun(next: LayoutRun | undefined) {
    run = next;
    updateBusy();
    $("#arrange").textContent = run ? "Arranging…" : "Auto-arrange";
    updateArrangeButton();
  }

  function setUndo(undo: ArrangementUndo | null) {
    arrangementUndo = undo;
    $("#undo-layout").hidden = !undo;
  }

  function cancelLayout() {
    layoutClient.cancel();
    setRun(undefined);
  }

  function applyLayout(
    heights: Map<string, number>,
    options: {
      undoMethod?: LayoutMethod;
      fitView?: boolean;
      geometry?: string;
    },
  ) {
    const workspace = state;
    const view = { ...state.view };
    const method = state.layoutMethod;
    const undoMethod =
      options.undoMethod && (run?.undoMethod ?? options.undoMethod);
    function complete(
      positions: Map<string, Point>,
      requested?: LayoutRun["focus"],
    ) {
      const fitView =
        options.fitView && !isDragging() && sameView(view, state.view);
      const focus =
        requested && !isDragging() && sameView(requested.view, state.view)
          ? requested.selection
          : null;
      if (undoMethod)
        setUndo({
          dataset: state.dataset,
          positions: new Map(
            state.nodes.map((n) => [n.type, { x: n.x, y: n.y }]),
          ),
          view: { ...state.view },
          method: undoMethod,
        });
      applyPositions(positions);
      if (fitView) fit();
      else if (focus) focusType(focus.type, focus.field);
      scheduleEdges();
      save();
    }
    if (method === "standard") {
      cancelLayout();
      complete(standardPositions(heights));
      return;
    }
    const geometry = options.geometry ?? layoutGeometry(heights);
    const current: LayoutRun = { undoMethod };
    setRun(current);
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
          run === current &&
          state === workspace &&
          geometry === layoutGeometry(measuredHeights())
        )
          complete(positions, current.focus);
      })
      .catch((error: unknown) => {
        if (
          run === current &&
          !(error instanceof Error && error.name === "AbortError")
        ) {
          console.warn("Layout failed", error);
          onLayoutError();
        }
      })
      .finally(() => {
        if (run === current) setRun(undefined);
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
    setUndo(null);
    applyLayout(heights, { geometry: signature });
    save();
  }

  function arrangeExpanded(heights?: Map<string, number>) {
    cancelLayout();
    setUndo(null);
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
    const { positions, view, method } = arrangementUndo;
    cancelLayout();
    for (const node of state.nodes)
      Object.assign(node, positions.get(node.type));
    state.view = { ...view };
    state.layoutMethod = method;
    layoutSignature = layoutGeometry(measuredHeights());
    setUndo(null);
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
        undoMethod: previousMethod,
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
      if (run)
        run.focus = selection
          ? { selection, view: { ...state.view } }
          : undefined;
    },
    reset() {
      cancelLayout();
      setUndo(null);
      layoutSignature = "";
    },
  };
}
