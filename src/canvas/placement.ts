import type { Point, Rect, View } from "../types.ts";
import { clamp } from "../workspace/graph.ts";

const GAP = 48;

// Explicit navigation centers the destination, recovering from overview-scale
// zoom. Fit its width on narrow screens; keep tall types readable from the top.
export function focusRect(view: View, viewport: Rect, rect: Rect): View {
  const zoom = clamp(
    Math.min(view.zoom < 0.6 ? 1 : view.zoom, viewport.width / rect.width),
    0.15,
    2,
  );
  const width = Math.min(rect.width * zoom, viewport.width);
  const height = Math.min(rect.height * zoom, viewport.height);
  return {
    x: viewport.x + (viewport.width - width) / 2 - rect.x * zoom,
    y: viewport.y + (viewport.height - height) / 2 - rect.y * zoom,
    zoom,
  };
}

// Reveal only the leading portion of cards larger than the viewport. In
// particular, opening a tall type must show its heading, not its last fields.
export function revealRect(view: View, viewport: Rect, rect: Rect): View {
  const width = Math.min(rect.width * view.zoom, viewport.width);
  const height = Math.min(rect.height * view.zoom, viewport.height);
  return {
    x: clamp(
      view.x,
      viewport.x - rect.x * view.zoom,
      viewport.x + viewport.width - rect.x * view.zoom - width,
    ),
    y: clamp(
      view.y,
      viewport.y - rect.y * view.zoom,
      viewport.y + viewport.height - rect.y * view.zoom - height,
    ),
    zoom: view.zoom,
  };
}

// Choose a nearby gap without moving existing cards. All geometry is measured
// in world coordinates; focus is the part of the new card the user asked for.
export function placeNode(
  size: Pick<Rect, "width" | "height">,
  obstacles: Rect[],
  viewport: Rect,
  preferred: Point,
  focus: Rect = { x: 0, y: 0, ...size },
): Point {
  const visible = {
    ...focus,
    width: Math.min(focus.width, viewport.width),
    height: Math.min(focus.height, viewport.height),
  };
  const visibleX = clamp(
    preferred.x,
    viewport.x - visible.x,
    viewport.x + viewport.width - visible.x - visible.width,
  );
  const visibleY = clamp(
    preferred.y,
    viewport.y - visible.y,
    viewport.y + viewport.height - visible.y - visible.height,
  );
  const columns = new Set([
    preferred.x,
    visibleX,
    ...obstacles.flatMap((r) => [r.x + r.width + GAP, r.x - size.width - GAP]),
  ]);
  let best = preferred;
  let bestScore = Infinity;
  for (const x of columns) {
    // In this column, merge occupied vertical intervals and inspect their gaps.
    // This avoids an unbounded spiral search or a cubic grid of candidates.
    const blocked = obstacles
      .filter((r) => x < r.x + r.width + GAP && x + size.width + GAP > r.x)
      .map((r) => ({
        start: r.y - size.height - GAP,
        end: r.y + r.height + GAP,
      }))
      .sort((a, b) => a.start - b.start);
    function consider(start: number, end: number) {
      for (const y of [
        clamp(preferred.y, start, end),
        clamp(visibleY, start, end),
      ]) {
        const dx = Math.max(
          viewport.x - (x + visible.x),
          x + visible.x + visible.width - viewport.x - viewport.width,
          0,
        );
        const dy = Math.max(
          viewport.y - (y + visible.y),
          y + visible.y + visible.height - viewport.y - viewport.height,
          0,
        );
        const score =
          Math.abs(x - preferred.x) +
          2 * Math.abs(y - preferred.y) +
          5 * (dx + dy);
        if (score < bestScore) {
          best = { x, y };
          bestScore = score;
        }
      }
    }
    let end = -Infinity;
    for (const interval of blocked) {
      if (interval.start >= end) consider(end, interval.start);
      end = Math.max(end, interval.end);
    }
    consider(end, Infinity);
  }
  return best;
}
