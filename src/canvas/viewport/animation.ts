import type { View } from "../../types.ts";

// Workspace.view is the destination; the temporary display view keeps cards,
// SVG paths and the grid synchronized throughout an interruptible jump.
export function createViewAnimation(render: (view: View) => void) {
  let frame = 0;
  let current: View | undefined;
  function stop() {
    cancelAnimationFrame(frame);
    frame = 0;
    const view = current;
    current = undefined;
    return view;
  }
  return {
    stop,
    get current() {
      return current;
    },
    start(from: View, to: View, complete: () => void) {
      stop();
      if (
        matchMedia("(prefers-reduced-motion: reduce)").matches ||
        (from.x === to.x && from.y === to.y && from.zoom === to.zoom)
      ) {
        render(to);
        complete();
        return;
      }
      const start = performance.now();
      current = { ...from };
      render(current);
      function tick(now: number) {
        const progress = Math.min(1, (now - start) / 240);
        const t = 1 - (1 - progress) ** 3;
        current = {
          x: from.x + (to.x - from.x) * t,
          y: from.y + (to.y - from.y) * t,
          zoom: from.zoom + (to.zoom - from.zoom) * t,
        };
        if (progress === 1) {
          current = undefined;
          frame = 0;
          render(to);
          complete();
        } else {
          render(current);
          frame = requestAnimationFrame(tick);
        }
      }
      frame = requestAnimationFrame(tick);
    },
  };
}
