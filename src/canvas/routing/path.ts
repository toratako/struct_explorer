import type { Point, Rect } from "../../types.ts";
import { createObstacleIndex, EPS } from "./obstacles.ts";

export interface Port extends Point {
  side: number;
}
interface QueueItem {
  key: number;
  score: number;
  cost: number;
}
const BEND_COST = 24;

// Orthogonal routes use visible ports and avoid the interiors of every card.
const same = (a: number, b: number) => Math.abs(a - b) < EPS;
export function inside(p: Point, r: Rect) {
  return (
    p.x > r.x + EPS &&
    p.x < r.x + r.width - EPS &&
    p.y > r.y + EPS &&
    p.y < r.y + r.height - EPS
  );
}
export function intersects(a: Point, b: Point, r: Rect) {
  if (same(a.x, b.x))
    return (
      a.x > r.x + EPS &&
      a.x < r.x + r.width - EPS &&
      Math.max(a.y, b.y) > r.y + EPS &&
      Math.min(a.y, b.y) < r.y + r.height - EPS
    );
  if (same(a.y, b.y))
    return (
      a.y > r.y + EPS &&
      a.y < r.y + r.height - EPS &&
      Math.max(a.x, b.x) > r.x + EPS &&
      Math.min(a.x, b.x) < r.x + r.width - EPS
    );
  throw new Error("Route segments must be orthogonal");
}
const distance = (a: Point, b: Point) =>
  Math.abs(a.x - b.x) + Math.abs(a.y - b.y);

class Queue {
  items: QueueItem[] = [];
  // On equal estimates, finish the more advanced route first. Otherwise the
  // entire rectangle between diagonal ports can have identical priority.
  private precedes(a: QueueItem, b: QueueItem) {
    return a.cost < b.cost || (a.cost === b.cost && a.score > b.score);
  }
  push(item: QueueItem) {
    let i = this.items.length;
    this.items.push(item);
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (!this.precedes(item, this.items[parent])) break;
      this.items[i] = this.items[parent];
      i = parent;
    }
    this.items[i] = item;
  }
  pop() {
    const first = this.items[0],
      last = this.items.pop()!;
    if (this.items.length) {
      let i = 0;
      while (i * 2 + 1 < this.items.length) {
        let child = i * 2 + 1;
        if (
          child + 1 < this.items.length &&
          this.precedes(this.items[child + 1], this.items[child])
        )
          child++;
        if (!this.precedes(this.items[child], last)) break;
        this.items[i] = this.items[child];
        i = child;
      }
      this.items[i] = last;
    }
    return first;
  }
}

// Where a limit falls among sorted values is unpredictable, so count the values
// below it, or up to it, without branching on each comparison.
function countBelow(sorted: Float64Array, size: number, limit: number) {
  let count = 0;
  while (size > 0) {
    const half = (size + 1) >>> 1;
    count += Number(sorted[count + half - 1] < limit) * half;
    size -= half;
  }
  return count;
}
function countUpTo(sorted: Float64Array, size: number, limit: number) {
  let count = 0;
  while (size > 0) {
    const half = (size + 1) >>> 1;
    count += Number(sorted[count + half - 1] <= limit) * half;
    size -= half;
  }
  return count;
}
function insert(values: Float64Array, size: number, at: number, value: number) {
  values.copyWithin(at + 1, at, size);
  values[at] = value;
}

// Parallel segments by fixed coordinate, newest first among equals. Their
// starts and ends are also sorted on their own, to count the segments that
// contain a point without a scan.
interface Block {
  size: number;
  fixed: Float64Array;
  min: Float64Array;
  max: Float64Array;
  starts: Float64Array;
  ends: Float64Array;
}
// A position in the index is a block number and an offset within the block.
const BLOCK_BITS = 9,
  BLOCK_SIZE = 1 << BLOCK_BITS;

function createBlock(source?: Block, from = 0, size = 0): Block {
  const copy = (values?: Float64Array, sort = false) => {
    const part = new Float64Array(BLOCK_SIZE);
    if (values) part.set(values.subarray(from, from + size));
    if (sort) part.subarray(0, size).sort();
    return part;
  };
  return {
    size,
    fixed: copy(source?.fixed),
    min: copy(source?.min),
    max: copy(source?.max),
    starts: copy(source?.min, true),
    ends: copy(source?.max, true),
  };
}

// A row or column of the plane, positioned among the segments parallel to it.
// Segments near enough to overlap lie from near to far, and those exactly on
// the line from before to after. Every step along or up to it shares these.
interface Line {
  at: number;
  near: number;
  before: number;
  after: number;
  far: number;
}

function createSegmentIndex() {
  const blocks = [createBlock()];
  // The first block that reaches the value, or the last one.
  function find(value: number) {
    let low = 0,
      high = blocks.length - 1;
    while (low < high) {
      const mid = (low + high) >>> 1;
      const { fixed, size } = blocks[mid];
      if (fixed[size - 1] < value) low = mid + 1;
      else high = mid;
    }
    return low;
  }
  function before(value: number) {
    const at = find(value),
      { fixed, size } = blocks[at];
    return (at << BLOCK_BITS) + countBelow(fixed, size, value);
  }
  function after(value: number) {
    let at = find(value);
    while (at + 1 < blocks.length && blocks[at + 1].fixed[0] <= value) at++;
    const { fixed, size } = blocks[at];
    return (at << BLOCK_BITS) + countUpTo(fixed, size, value);
  }
  return {
    add(fixed: number, min: number, max: number) {
      const at = find(fixed),
        block = blocks[at],
        size = block.size++;
      const i = countBelow(block.fixed, size, fixed);
      insert(block.fixed, size, i, fixed);
      insert(block.min, size, i, min);
      insert(block.max, size, i, max);
      insert(block.starts, size, countBelow(block.starts, size, min), min);
      insert(block.ends, size, countBelow(block.ends, size, max), max);
      const half = BLOCK_SIZE / 2;
      if (block.size === BLOCK_SIZE)
        blocks.splice(
          at,
          1,
          createBlock(block, 0, half),
          createBlock(block, half, half),
        );
    },
    line: (at: number): Line => ({
      at,
      near: before(at - 5),
      before: before(at),
      after: after(at),
      far: before(at + 5),
    }),
    overlapCost(line: Line, min: number, max: number) {
      let cost = 0;
      for (let from = line.near; from < line.far;) {
        const at = from >> BLOCK_BITS,
          block = blocks[at],
          end = Math.min(line.far - (at << BLOCK_BITS), block.size);
        for (let i = from & (BLOCK_SIZE - 1); i < end; i++) {
          const overlap =
            Math.min(max, block.max[i]) - Math.max(min, block.min[i]);
          if (overlap > 0 && Math.abs(line.at - block.fixed[i]) < 5)
            cost += overlap * 4 + 40;
        }
        from = (at + 1) << BLOCK_BITS;
      }
      return cost;
    },
    // Count the segments between two positions that cross the line.
    crossings(line: Line, from: number, to: number) {
      let count = 0;
      while (from < to) {
        const at = from >> BLOCK_BITS,
          { size, min, max, starts, ends } = blocks[at],
          start = from & (BLOCK_SIZE - 1),
          end = Math.min(to - (at << BLOCK_BITS), size);
        if (end - start === size)
          count +=
            countBelow(starts, size, line.at) - countUpTo(ends, size, line.at);
        else
          for (let i = start; i < end; i++)
            count += Number(min[i] < line.at) - Number(max[i] <= line.at);
        from = (at + 1) << BLOCK_BITS;
      }
      return count;
    },
  };
}

export function createCongestionIndex(previous: Point[][] = []) {
  const horizontal = createSegmentIndex(),
    vertical = createSegmentIndex();
  function add(route: Point[]) {
    for (let i = 1; i < route.length; i++) {
      const a = route[i - 1],
        b = route[i];
      const h = same(a.y, b.y);
      const min = h ? Math.min(a.x, b.x) : Math.min(a.y, b.y),
        max = h ? Math.max(a.x, b.x) : Math.max(a.y, b.y);
      // A point never overlaps or crosses a line, but would count as an end
      // without a start.
      if (min < max) (h ? horizontal : vertical).add(h ? a.y : a.x, min, max);
    }
  }
  for (const route of previous) add(route);
  const row = horizontal.line,
    column = vertical.line;
  function step(h: boolean, line: Line, from: Line, to: Line) {
    let cost = (h ? horizontal : vertical).overlapCost(line, from.at, to.at);
    let crossings = (h ? vertical : horizontal).crossings(
      line,
      from.after,
      to.before,
    );
    if (Number.isInteger(cost)) return cost + crossings * 45;
    // Ties between routes depend on the exact cost. With a fraction, the
    // product would round differently from adding each crossing.
    for (; crossings > 0; crossings--) cost += 45;
    return cost;
  }
  function cost(a: Point, b: Point) {
    return same(a.y, b.y)
      ? step(
          true,
          row(a.y),
          column(Math.min(a.x, b.x)),
          column(Math.max(a.x, b.x)),
        )
      : step(
          false,
          column(a.x),
          row(Math.min(a.y, b.y)),
          row(Math.max(a.y, b.y)),
        );
  }
  return { add, cost, row, column, step };
}

function simplify(path: Point[]) {
  const distinct = path.filter(
    (p, i) => !i || p.x !== path[i - 1].x || p.y !== path[i - 1].y,
  );
  return distinct.filter((p, i) => {
    const a = distinct[i - 1],
      b = distinct[i + 1];
    return (
      !a ||
      !b ||
      !(
        (a.x === p.x && p.x === b.x && (p.y - a.y) * (b.y - p.y) >= 0) ||
        (a.y === p.y && p.y === b.y && (p.x - a.x) * (b.x - p.x) >= 0)
      )
    );
  });
}

export function routeEdge(
  start: Port,
  end: Port,
  cards: Rect[],
  previous: Point[][] = [],
  lane = 0,
  obstacles = createObstacleIndex(cards),
  congestion = createCongestionIndex(previous),
) {
  // An occluded port has no visible connection; never invent a line through a card.
  if (obstacles.inside(start) || obstacles.inside(end)) return [];
  const gap = 18 + (lane % 7) * 7;
  const escape = (port: Port) => ({
    x: port.x + port.side * obstacles.escapeDistance(port, port.side, gap),
    y: port.y,
  });
  const source = escape(start),
    target = escape(end);
  if (obstacles.intersects(start, source) || obstacles.intersects(end, target))
    return [];
  // When both escape ports share a corridor every dogleg below collapses
  // to the same straight segment. Its congestion cannot change the choice.
  if (
    (source.x === target.x || source.y === target.y) &&
    !obstacles.intersects(source, target)
  )
    return simplify([start, source, target, end]);
  // Most connections need only an open corridor between their escape ports.
  // Check those complete segments before searching the Cartesian obstacle grid.
  // Every candidate still checks every obstacle through the shared index.
  const midX = (source.x + target.x) / 2,
    midY = (source.y + target.y) / 2;
  const candidates = [
    [{ x: source.x, y: target.y }],
    [{ x: target.x, y: source.y }],
    [
      { x: midX, y: source.y },
      { x: midX, y: target.y },
    ],
    [
      { x: source.x, y: midY },
      { x: target.x, y: midY },
    ],
  ];
  const minimum =
    distance(start, end) + (start.y === end.y ? 0 : 2 * BEND_COST);
  let best: Point[] | undefined;
  let bestCost = Infinity;
  function consider(bends: Point[]) {
    const path = simplify([start, source, ...bends, target, end]);
    let cost = (path.length - 2) * BEND_COST;
    for (let i = 1; i < path.length; i++) {
      const a = path[i - 1],
        b = path[i];
      if (obstacles.intersects(a, b)) return;
      cost += distance(a, b) + congestion.cost(a, b);
      if (cost >= bestCost) return;
    }
    best = path;
    bestCost = cost;
  }
  for (const bends of candidates) {
    consider(bends);
    if (bestCost === minimum) break;
  }
  if (best) return best;
  // Across many ranks, searching the Cartesian grid for every connection
  // spends most of its time exploring rows far away from either port.
  if (cards.length >= 64) {
    const forward = obstacles.columnBends(source, target, gap);
    if (forward) {
      consider(forward);
      consider(obstacles.columnBends(target, source, gap)!.reverse());
      if (best) return best;
    }
  }
  const columns = (top: number, bottom: number) =>
    [
      ...new Set([
        source.x,
        target.x,
        ...obstacles.lefts(top, bottom).map((x) => x - gap),
        ...obstacles.rights(top, bottom).map((x) => x + gap),
      ]),
    ].sort((a, b) => a - b);
  const rows = (rectangles: Rect[]) =>
    [
      ...new Set([
        source.y,
        target.y,
        ...rectangles.flatMap((r) => [r.y - gap, r.y + r.height + gap]),
      ]),
    ].sort((a, b) => a - b);
  const nearby = [
    ...new Set([
      ...obstacles.beside(source.y, gap),
      ...obstacles.beside(target.y, gap),
    ]),
  ];
  // Try the rows around the ports first. Cards outside that horizontal band
  // cannot obstruct it, so their columns only subdivide traversable segments.
  // Enclosures can require leaving the band; retain the full-grid fallback.
  const localRows = rows(nearby);
  const top = localRows[0],
    bottom = localRows[localRows.length - 1];
  const local = search(columns(top, bottom), localRows);
  return local.length || nearby.length === cards.length
    ? local
    : search(columns(-Infinity, Infinity), rows(cards));

  function search(xs: number[], ys: number[]) {
    const width = xs.length;
    const columnLines = xs.map(congestion.column),
      rowLines = ys.map(congestion.row);
    // Most of the full Cartesian grid is never visited. Number the points as
    // A* reaches them, so that only this lookup covers the entire grid.
    const ids = new Int32Array(width * ys.length);
    const points: Point[] = [source],
      cells = [-1];
    // Two entries for each point: 0 horizontal, 1 vertical. A step leads right
    // or down from its point, and is shared by both arrival directions.
    const costs = [Infinity, Infinity],
      parents = [0, 0],
      steps = [-1, -1];
    function reach(cell: number) {
      if (!ids[cell]) {
        ids[cell] = points.length;
        points.push({ x: xs[cell % width], y: ys[Math.floor(cell / width)] });
        cells.push(cell);
        costs.push(Infinity, Infinity);
        parents.push(0, 0);
        steps.push(-1, -1);
      }
      return ids[cell];
    }
    function measure(cell: number, direction: number, a: Point, b: Point) {
      const travel = distance(a, b);
      // Any longer step would also intersect a card that contains its end.
      if (travel < EPS && obstacles.inside(b)) return Infinity;
      if (obstacles.intersects(a, b)) return Infinity;
      const column = cell % width,
        row = Math.floor(cell / width);
      if (direction === 0)
        return (
          travel +
          congestion.step(
            true,
            rowLines[row],
            columnLines[column],
            columnLines[column + 1],
          )
        );
      // Rows this close count as one, with no segments between them.
      if (travel < EPS) return travel;
      return (
        travel +
        congestion.step(
          false,
          columnLines[column],
          rowLines[row],
          rowLines[row + 1],
        )
      );
    }
    const from = reach(ys.indexOf(source.y) * width + xs.indexOf(source.x));
    const to = reach(ys.indexOf(target.y) * width + xs.indexOf(target.x));
    const queue = new Queue();
    const initial = from * 2;
    costs[initial] = 0;
    // A route arriving horizontally must still turn if it needs vertical
    // travel (and vice versa). Every such turn costs at least one bend.
    const estimate = (p: Point, direction: number) => {
      const needsTurn = direction === 0 ? p.y !== target.y : p.x !== target.x;
      return distance(p, target) + (needsTurn ? BEND_COST : 0);
    };
    queue.push({ key: initial, score: 0, cost: estimate(source, 0) });
    let finish = 0;
    while (queue.items.length) {
      const current = queue.pop();
      if (current.score !== costs[current.key]) continue;
      const at = current.key >> 1,
        direction = current.key & 1;
      if (at === to) {
        finish = current.key;
        break;
      }
      const cell = cells[at],
        x = cell % width;
      const neighbors = [
        x > 0 ? cell - 1 : -1,
        x + 1 < width ? cell + 1 : -1,
        cell - width,
        cell + width < ids.length ? cell + width : -1,
      ];
      for (let side = 0; side < 4; side++) {
        if (neighbors[side] < 0) continue;
        const next = reach(neighbors[side]),
          nextDirection = side >> 1;
        const key = next * 2 + nextDirection,
          segment = (side & 1 ? at : next) * 2 + nextDirection;
        if (steps[segment] < 0)
          steps[segment] = measure(
            Math.min(cell, neighbors[side]),
            nextDirection,
            points[at],
            points[next],
          );
        const score =
          current.score +
          steps[segment] +
          (direction !== nextDirection ? BEND_COST : 0);
        if (score >= costs[key]) continue;
        // An arrival along the other axis can pay one bend and take any
        // continuation available from here. Strict inequality preserves ties.
        if (score > costs[key ^ 1] + BEND_COST) continue;
        costs[key] = score;
        parents[key] = current.key;
        queue.push({
          key,
          score,
          cost: score + estimate(points[next], nextDirection),
        });
      }
    }
    if (!finish) return [];
    const path: Point[] = [end];
    for (let key = finish; key; key = parents[key]) path.push(points[key >> 1]);
    path.push(start);
    path.reverse();
    return simplify(path);
  }
}

export function roundedPoints(
  points: Point[],
  cards: Rect[] | ReturnType<typeof createObstacleIndex> = [],
) {
  if (points.length < 2) return [];
  const obstacles = Array.isArray(cards) ? createObstacleIndex(cards) : cards;
  const rounded = [points[0]];
  for (let i = 1; i < points.length - 1; i++) {
    const a = points[i - 1],
      p = points[i],
      b = points[i + 1];
    const radius = Math.min(6, distance(a, p) / 2, distance(p, b) / 2);
    let before = {
      x: p.x + Math.sign(a.x - p.x) * radius,
      y: p.y + Math.sign(a.y - p.y) * radius,
    };
    let after = {
      x: p.x + Math.sign(b.x - p.x) * radius,
      y: p.y + Math.sign(b.y - p.y) * radius,
    };
    // A rounded bend must not cut through a corner that the straight path clears.
    const left = Math.min(before.x, p.x, after.x),
      right = Math.max(before.x, p.x, after.x);
    const top = Math.min(before.y, p.y, after.y),
      bottom = Math.max(before.y, p.y, after.y);
    if (obstacles.overlaps(left, top, right, bottom)) {
      before = p;
      after = p;
    }
    rounded.push(before, p, after);
  }
  rounded.push(points.at(-1)!);
  return rounded;
}
