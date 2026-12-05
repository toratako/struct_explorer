import type { Point, Rect } from "../../types.ts";

interface Span {
  top: number;
  bottom: number;
}
interface Column {
  left: number;
  right: number;
  spans: Span[];
}

// Gaps between columns are clear for their full height. Index the occupied
// vertical intervals once so a long edge can cross each column in a free row.
export function indexColumns(cards: Rect[]) {
  const columns: Column[] = [];
  for (const card of cards.slice().sort((a, b) => a.x - b.x)) {
    let column = columns.at(-1);
    if (!column || column.right < card.x) {
      column = { left: card.x, right: card.x, spans: [] };
      columns.push(column);
    }
    column.right = Math.max(column.right, card.x + card.width);
    column.spans.push({ top: card.y, bottom: card.y + card.height });
  }
  for (const column of columns) {
    const merged: Span[] = [];
    for (const span of column.spans.sort((a, b) => a.top - b.top)) {
      const last = merged.at(-1);
      if (last && last.bottom >= span.top)
        last.bottom = Math.max(last.bottom, span.bottom);
      else merged.push(span);
    }
    column.spans = merged;
  }
  return columns;
}

function crossingY(spans: Span[], y: number, gap: number) {
  let lo = 0,
    hi = spans.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (spans[mid].bottom < y) lo = mid + 1;
    else hi = mid;
  }
  const next = spans[lo];
  if (next && y - next.top > next.bottom - y) lo++;
  const above = spans[lo - 1]?.bottom ?? -Infinity;
  const below = spans[lo]?.top ?? Infinity;
  const margin = Math.min(gap, (below - above) / 2);
  return Math.max(above + margin, Math.min(y, below - margin));
}

export function columnBends(
  columns: Column[],
  a: Point,
  b: Point,
  gap: number,
) {
  const rightward = a.x < b.x;
  const left = Math.min(a.x, b.x),
    right = Math.max(a.x, b.x);
  const crossed = columns.filter((c) => c.right > left && c.left < right);
  // A port in an overlapping column may need to escape around a local card.
  // Leave that case to the general obstacle search.
  if (
    !crossed.length ||
    crossed[0].left < left ||
    crossed.at(-1)!.right > right
  )
    return;
  if (!rightward) crossed.reverse();

  const bends: Point[] = [];
  let x = a.x,
    y = a.y;
  for (let i = 0; i < crossed.length; i++) {
    const column = crossed[i];
    y = crossingY(column.spans, y, gap);
    bends.push({ x, y });
    const next = crossed[i + 1];
    x = !next
      ? b.x
      : rightward
        ? column.right + Math.min(gap, (next.left - column.right) / 2)
        : column.left - Math.min(gap, (column.left - next.right) / 2);
    bends.push({ x, y });
  }
  return bends;
}
