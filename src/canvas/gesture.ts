import type { GraphNode, Point } from "../types.ts";
import { $, closest } from "../ui/dom.ts";

export type Grab =
  { kind: "card"; node: GraphNode } | { kind: "view"; edge: SVGElement | null };

interface Press {
  grab: Grab;
  origin: Point;
  focus: HTMLElement;
}

interface Held extends Press {
  phase: "pressed" | "dragging";
  pointer: number;
  start: Point;
}

type Gesture =
  | { phase: "idle" }
  | Held
  // Released in place: the browser's click and double-click events follow.
  | { phase: "clicked"; grab: Grab };

interface CanvasGestureOptions {
  onPress: (event: PointerEvent) => Press | undefined;
  onDragStart: () => void;
  onDrag: (grab: Grab, origin: Point, distance: Point) => void;
  onRelease: () => void;
  onEdgeClick: (edge: SVGElement, point: Point) => void;
  onHeaderDoubleClick: (type: string) => void;
}

export function createCanvasGesture({
  onPress,
  onDragStart,
  onDrag,
  onRelease,
  onEdgeClick,
  onHeaderDoubleClick,
}: CanvasGestureOptions) {
  const canvas = $("#canvas");
  let gesture: Gesture = { phase: "idle" };

  const held = () =>
    gesture.phase === "pressed" || gesture.phase === "dragging"
      ? gesture
      : undefined;

  canvas.addEventListener("pointerdown", (event) => {
    if (held() || event.button !== 0) return;
    gesture = { phase: "idle" };
    const press = onPress(event);
    if (!press) return;
    gesture = {
      phase: "pressed",
      ...press,
      pointer: event.pointerId,
      start: { x: event.clientX, y: event.clientY },
    };
    // Capture on the canvas so releasing a drag never clicks a control below it.
    canvas.setPointerCapture(event.pointerId);
    press.focus.focus({ preventScroll: true });
    event.preventDefault();
  });
  canvas.addEventListener("pointermove", (event) => {
    const current = held();
    if (!current || event.pointerId !== current.pointer) return;
    const distance = {
      x: event.clientX - current.start.x,
      y: event.clientY - current.start.y,
    };
    if (current.phase === "pressed") {
      if (Math.hypot(distance.x, distance.y) < 4) return;
      current.phase = "dragging";
      onDragStart();
      canvas.classList.add("dragging");
      canvas.focus({ preventScroll: true });
    }
    onDrag(current.grab, current.origin, distance);
  });
  function release(event: PointerEvent) {
    const current = held();
    if (!current || event.pointerId !== current.pointer) return;
    gesture =
      event.type === "pointerup" && current.phase === "pressed"
        ? { phase: "clicked", grab: current.grab }
        : { phase: "idle" };
    canvas.classList.remove("dragging");
    onRelease();
  }
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("lostpointercapture", release);
  canvas.addEventListener("click", (event) => {
    if (gesture.phase !== "clicked" || gesture.grab.kind !== "view") return;
    const { edge } = gesture.grab;
    if (!edge) return;
    onEdgeClick(edge, { x: event.clientX, y: event.clientY });
    gesture = { phase: "idle" };
  });
  canvas.addEventListener("dblclick", (event) => {
    if (gesture.phase !== "clicked" || gesture.grab.kind !== "card") return;
    if (event.target !== canvas && !closest(event, "[data-drag]")) return;
    event.preventDefault();
    onHeaderDoubleClick(gesture.grab.node.type);
  });

  return {
    isHeld: () => Boolean(held()),
    // A key press or a dataset switch can remove a card that is still held.
    releaseRemoved(nodes: GraphNode[]) {
      const current = held();
      if (current?.grab.kind !== "card" || nodes.includes(current.grab.node))
        return;
      gesture = { phase: "idle" };
      canvas.classList.remove("dragging");
    },
    rebasePan(dx: number, dy: number) {
      const current = held();
      if (current?.grab.kind !== "view") return;
      current.origin.x += dx;
      current.origin.y += dy;
    },
  };
}
