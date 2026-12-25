import type { View, Workspace } from "../../types.ts";
import { zoomAt } from "../../workspace/graph.ts";
import { $ } from "../../ui/dom.ts";
import { createViewAnimation } from "./animation.ts";
import type { Bounds } from "../routing/svg.ts";
import { createEdgeViewport } from "../edges/viewport.ts";
import { createSemanticZoom } from "./lod.ts";

interface ViewportOptions {
  getState: () => Workspace | undefined;
  nodeElements: Map<string, HTMLElement>;
  save: () => void;
  beforeDraw: () => void;
  beforeMove: () => void;
  onZoom: () => void;
  onEdgeViewport: (bounds: Bounds | undefined) => void;
}

// Own the displayed view, animation and queued wheel paint together so direct
// input and workspace restoration can supersede pending frames consistently.
export function createCanvasViewport({
  getState,
  nodeElements,
  save,
  beforeDraw,
  beforeMove,
  onZoom,
  onEdgeViewport,
}: ViewportOptions) {
  const canvas = $("#canvas");
  const world = $("#world");
  const edgeViewport = createEdgeViewport(onEdgeViewport);
  const zoomValue = $("#zoom-value");
  const slider = $<HTMLInputElement>("#zoom-slider");
  let pendingPaint: { frame: number; wheel: boolean } | undefined;
  let displayed: View | undefined;
  let displayedPercent: number | undefined;
  let canvasRect: DOMRect | undefined;
  let width = 0,
    height = 0;
  const motion = createViewAnimation(draw);
  const semanticZoom = createSemanticZoom(nodeElements, canvas);

  function update(refreshNodes = false) {
    draw(motion.current ?? getState()!.view, refreshNodes);
  }

  function draw(view: View, refreshNodes = false) {
    // A direct action (slider, navigation, restoration) supersedes a queued paint.
    const moving = Boolean(pendingPaint?.wheel || motion.current);
    if (pendingPaint) cancelAnimationFrame(pendingPaint.frame);
    pendingPaint = undefined;
    beforeDraw();
    const { x, y, zoom } = view;
    const moved = displayed?.x !== x || displayed?.y !== y;
    const scaled = displayed?.zoom !== zoom;
    if (moved || scaled) {
      world.style.transform = `translate(${x}px,${y}px) scale(${zoom})`;
      if (moved) canvas.style.backgroundPosition = `${x}px ${y}px`;
      if (scaled) canvas.style.backgroundSize = `${22 * zoom}px ${22 * zoom}px`;
      displayed = { x, y, zoom };
    }
    if (moved || scaled || refreshNodes)
      edgeViewport.draw(view, getState()?.edges.length ?? 0);
    semanticZoom.update(view, getState(), width, height, moving);
    const percent = Math.round(zoom * 100);
    if (percent !== displayedPercent) {
      displayedPercent = percent;
      zoomValue.textContent = `${percent}%`;
      slider.value = String(percent);
      slider.setAttribute("aria-valuetext", `${percent}%`);
    }
  }

  function schedulePaint(wheel = false) {
    pendingPaint ??= {
      frame: requestAnimationFrame(() => update()),
      wheel: false,
    };
    pendingPaint.wheel ||= wheel;
  }

  function resize() {
    canvasRect = undefined;
    width = canvas.clientWidth;
    height = canvas.clientHeight;
    edgeViewport.resize(width, height);
    if (displayed)
      semanticZoom.update(displayed, getState(), width, height, false);
  }
  resize();

  function stop() {
    const view = motion.stop();
    const state = getState();
    if (view && state) {
      state.view = view;
      update();
      save();
    }
    canvas.removeAttribute("data-navigating");
  }

  function move(view: View, complete = () => {}) {
    const state = getState()!;
    const from = motion.stop() ?? state.view;
    state.view = { ...view };
    beforeMove();
    canvas.setAttribute("data-navigating", "true");
    motion.start(from, state.view, () => {
      canvas.removeAttribute("data-navigating");
      complete();
    });
    save();
  }

  function area() {
    const bounds = canvas.getBoundingClientRect();
    const controlsTop = Math.min(
      ...[...$(".canvas-bottom").children]
        .filter((el) => el.getClientRects().length)
        .map((el) => el.getBoundingClientRect().top - bounds.top),
    );
    return {
      x: 12,
      y: 12,
      width: Math.max(1, bounds.width - 24),
      height: Math.max(1, Math.min(bounds.height, controlsTop) - 24),
    };
  }

  slider.addEventListener("input", () => {
    const state = getState();
    if (!state) return;
    stop();
    onZoom();
    beforeMove();
    state.view = zoomAt(
      state.view,
      Number(slider.value) / 100,
      canvas.clientWidth / 2,
      canvas.clientHeight / 2,
    );
    update();
    save();
  });
  canvas.addEventListener(
    "wheel",
    (event) => {
      const state = getState();
      if (!state) return;
      event.preventDefault();
      if (!event.deltaY) return;
      if (!pendingPaint?.wheel) {
        stop();
        onZoom();
        beforeMove();
      }
      const rect = (canvasRect ??= canvas.getBoundingClientRect());
      const unit =
        event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? rect.height : 1;
      // Browser pinch gestures encode their scale as ctrl+wheel deltas. The
      // ordinary scroll-wheel gain makes a 1.5x pinch change the view by only 6%.
      const gain = event.ctrlKey ? 0.01 : 0.0015;
      const next = zoomAt(
        state.view,
        state.view.zoom * Math.exp(-event.deltaY * unit * gain),
        event.clientX - rect.left,
        event.clientY - rect.top,
      );
      if (next.zoom === state.view.zoom) return;
      state.view = next;
      // Retain every event's anchor, direction and clamping in the model, but
      // paint once per frame instead of forcing layout between wheel samples.
      if (!pendingPaint?.wheel) {
        schedulePaint(true);
        save();
      }
    },
    { passive: false },
  );

  function beginInteraction() {
    stop();
    // Controls can move/resize the canvas before its ResizeObserver paints.
    canvasRect = undefined;
  }
  document.addEventListener("pointerdown", beginInteraction, { capture: true });
  document.addEventListener("keydown", beginInteraction, { capture: true });
  const invalidateCanvasRect = () => {
    canvasRect = undefined;
  };
  window.addEventListener("resize", invalidateCanvasRect);
  window.addEventListener("scroll", invalidateCanvasRect, {
    capture: true,
    passive: true,
  });

  return {
    update,
    resize,
    schedulePaint,
    stop,
    move,
    area,
    get overview() {
      return semanticZoom.overview;
    },
    get canRevealFocus() {
      return !motion.current && !semanticZoom.updating;
    },
  };
}
