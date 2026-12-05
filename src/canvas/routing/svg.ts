import type { Point } from "../../types.ts";

export interface Bounds {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

// The first and last points are ports. Each rounded bend contributes the
// beginning, control and end of a quadratic curve between straight segments.
export interface DrawnPath {
  d: string;
  points: Point[];
  bounds: Bounds;
}

export function describePath(points: Point[]): DrawnPath {
  const bounds = {
    left: Infinity,
    top: Infinity,
    right: -Infinity,
    bottom: -Infinity,
  };
  for (const p of points) {
    bounds.left = Math.min(bounds.left, p.x);
    bounds.top = Math.min(bounds.top, p.y);
    bounds.right = Math.max(bounds.right, p.x);
    bounds.bottom = Math.max(bounds.bottom, p.y);
  }
  let d = "";
  if (points.length) {
    d = `M${points[0].x},${points[0].y}`;
    for (let i = 1; i < points.length - 1; i += 3) {
      const a = points[i],
        c = points[i + 1],
        b = points[i + 2];
      d += ` L${a.x},${a.y} Q${c.x},${c.y} ${b.x},${b.y}`;
    }
    const end = points.at(-1)!;
    d += ` L${end.x},${end.y}`;
  }
  return { d, points, bounds };
}

export const contains = (outer: Bounds, inner: Bounds) =>
  outer.left <= inner.left &&
  outer.top <= inner.top &&
  outer.right >= inner.right &&
  outer.bottom >= inner.bottom;

export function visiblePath(path: DrawnPath, clip: Bounds | undefined) {
  const { points, bounds } = path;
  if (!clip || !points.length || contains(clip, bounds)) return path.d;
  const { left, right, top, bottom } = clip;
  if (
    bounds.right < left ||
    bounds.left > right ||
    bounds.bottom < top ||
    bounds.top > bottom
  )
    return "";

  let d = "",
    lastX = NaN,
    lastY = NaN;
  function move(x: number, y: number) {
    if (x !== lastX || y !== lastY) d += `M${x},${y}`;
  }
  function line(a: Point, b: Point) {
    if (
      Math.max(a.x, b.x) < left ||
      Math.min(a.x, b.x) > right ||
      Math.max(a.y, b.y) < top ||
      Math.min(a.y, b.y) > bottom
    )
      return;
    // Every straight section is horizontal or vertical, so clamping its
    // endpoints preserves the exact line, in either travel direction.
    move(
      Math.max(left, Math.min(right, a.x)),
      Math.max(top, Math.min(bottom, a.y)),
    );
    lastX = Math.max(left, Math.min(right, b.x));
    lastY = Math.max(top, Math.min(bottom, b.y));
    d += `L${lastX},${lastY}`;
  }
  let p = points[0];
  for (let i = 1; i < points.length - 1; i += 3) {
    const a = points[i],
      c = points[i + 1],
      b = points[i + 2];
    line(p, a);
    // A bend spans at most six world units. Keep the original curve intact
    // even at the clip boundary, which lies outside the visible SVG surface.
    if (
      Math.max(a.x, b.x, c.x) >= left &&
      Math.min(a.x, b.x, c.x) <= right &&
      Math.max(a.y, b.y, c.y) >= top &&
      Math.min(a.y, b.y, c.y) <= bottom
    ) {
      move(a.x, a.y);
      d += `Q${c.x},${c.y} ${b.x},${b.y}`;
      lastX = b.x;
      lastY = b.y;
    }
    p = b;
  }
  line(p, points.at(-1)!);
  return d;
}
