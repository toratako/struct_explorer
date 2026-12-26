import type { Point, Rect } from "../../types.ts";
import { columnBends, indexColumns } from "./columns.ts";

export const EPS = 0.01;

interface Bounds {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

type Region = Bounds & ({ cards: Rect[] } | { a: Region; b: Region });

function region(cards: Rect[]): Region {
  let left = Infinity,
    top = Infinity,
    right = -Infinity,
    bottom = -Infinity;
  for (const r of cards) {
    left = Math.min(left, r.x);
    right = Math.max(right, r.x + r.width);
    top = Math.min(top, r.y);
    bottom = Math.max(bottom, r.y + r.height);
  }
  const bounds = { left, right, top, bottom };
  if (cards.length <= 8) return { ...bounds, cards };
  const sorted = cards
    .slice()
    .sort(
      right - left > bottom - top ? (a, b) => a.x - b.x : (a, b) => a.y - b.y,
    );
  const middle = sorted.length >> 1;
  return {
    ...bounds,
    a: region(sorted.slice(0, middle)),
    b: region(sorted.slice(middle)),
  };
}

// Card and port coordinates vary even on the same layout rank. Index the
// rectangles once so a new port height does not require scanning every card.
export function createObstacleIndex(cards: Rect[]) {
  const root = region(cards);
  let columns: ReturnType<typeof indexColumns> | undefined;
  function overlaps(
    left: number,
    top: number,
    right: number,
    bottom: number,
    node = root,
  ): boolean {
    if (
      node.left + EPS >= right ||
      node.right - EPS <= left ||
      node.top + EPS >= bottom ||
      node.bottom - EPS <= top
    )
      return false;
    if ("cards" in node) {
      for (const r of node.cards)
        if (
          r.x + EPS < right &&
          r.x + r.width - EPS > left &&
          r.y + EPS < bottom &&
          r.y + r.height - EPS > top &&
          r.width > 2 * EPS &&
          r.height > 2 * EPS
        )
          return true;
      return false;
    }
    return (
      overlaps(left, top, right, bottom, node.a) ||
      overlaps(left, top, right, bottom, node.b)
    );
  }
  function escapeDistance(port: Point, side: number, gap: number) {
    const left = side > 0 ? port.x : port.x - 2 * gap;
    const right = side > 0 ? port.x + 2 * gap : port.x;
    let room = gap;
    function visit(node: Region) {
      if (
        port.y <= node.top ||
        port.y >= node.bottom ||
        right <= node.left ||
        left >= node.right
      )
        return;
      if ("cards" in node) {
        for (const r of node.cards) {
          if (port.y <= r.y || port.y >= r.y + r.height) continue;
          const separation = side > 0 ? r.x - port.x : port.x - r.x - r.width;
          if (separation > EPS) room = Math.min(room, separation / 2);
        }
      } else {
        visit(node.a);
        visit(node.b);
      }
    }
    visit(root);
    return room;
  }
  // Cards at most the gap above or below a row, or on it, in no particular order.
  function beside(y: number, gap: number) {
    const found: Rect[] = [];
    function visit(node: Region) {
      if (y < node.top - gap || y > node.bottom + gap) return;
      if ("cards" in node) {
        for (const r of node.cards)
          if (y >= r.y - gap && y <= r.y + r.height + gap) found.push(r);
      } else {
        visit(node.a);
        visit(node.b);
      }
    }
    visit(root);
    return found;
  }
  // Cards in a column share their edges. List each edge within a band once,
  // without collecting all the cards there.
  function edges(edge: (r: Rect) => number) {
    const groups = new Map<number, Rect[]>();
    for (const r of cards) {
      const group = groups.get(edge(r));
      if (group) group.push(r);
      else groups.set(edge(r), [r]);
    }
    return (top: number, bottom: number) =>
      [...groups]
        .filter(([, group]) =>
          group.some((r) => r.y <= bottom && r.y + r.height >= top),
        )
        .map(([x]) => x);
  }
  // The standard layout aligns cards in columns. A line between columns
  // stays clear for its entire length, including every A* step along it.
  const openColumns = new Map<number, boolean>();
  const openRows = new Map<number, boolean>();
  function openLine(value: number, alongX: boolean) {
    const cache = alongX ? openRows : openColumns;
    let open = cache.get(value);
    if (open === undefined) {
      open = alongX
        ? !overlaps(-Infinity, value, Infinity, value)
        : !overlaps(value, -Infinity, value, Infinity);
      cache.set(value, open);
    }
    return open;
  }
  return {
    overlaps,
    escapeDistance,
    beside,
    lefts: edges((r) => r.x),
    rights: edges((r) => r.x + r.width),
    columnBends(a: Point, b: Point, gap: number) {
      columns ??= indexColumns(cards);
      return columnBends(columns, a, b, gap);
    },
    inside(p: Point) {
      return !openLine(p.x, false) && overlaps(p.x, p.y, p.x, p.y);
    },
    intersects(a: Point, b: Point) {
      return Math.abs(a.x - b.x) >= EPS
        ? !openLine(a.y, true) &&
            overlaps(Math.min(a.x, b.x), a.y, Math.max(a.x, b.x), a.y)
        : !openLine(a.x, false) &&
            overlaps(a.x, Math.min(a.y, b.y), a.x, Math.max(a.y, b.y));
    },
  };
}
