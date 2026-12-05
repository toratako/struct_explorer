import type { Point, Rect } from "../../types.ts";
import { createCongestionIndex, routeEdge, type Port } from "./path.ts";
import { createObstacleIndex } from "./obstacles.ts";

export interface RoutingConnection {
  key: string;
  start: Port;
  end: Port;
}

interface CachedRoute extends RoutingConnection {
  lane: number;
  points: Point[];
  bounds: Rect;
}

const samePort = (a: Port, b: Port) =>
  a.x === b.x && a.y === b.y && a.side === b.side;
const sameRect = (a: Rect, b: Rect) =>
  a.x === b.x && a.y === b.y && a.width === b.width && a.height === b.height;

function bounds(points: Point[]): Rect {
  const xs = points.map((p) => p.x),
    ys = points.map((p) => p.y);
  const x = Math.min(...xs),
    y = Math.min(...ys);
  // Include the router's maximum 60px escape lane and rounded bends.
  return {
    x: x - 66,
    y: y - 66,
    width: Math.max(...xs) - x + 132,
    height: Math.max(...ys) - y + 132,
  };
}

const overlaps = (a: Rect, b: Rect) =>
  a.x <= b.x + b.width &&
  a.x + a.width >= b.x &&
  a.y <= b.y + b.height &&
  a.y + a.height >= b.y;

// Geometry belongs to the canvas, not the viewport: pan, zoom and selection
// can reuse routes. A moved obstacle invalidates routes near its old or new bounds.
export function createEdgeRouter() {
  let cards = new Map<string, Rect>();
  let cache = new Map<string, CachedRoute>();
  let result: Point[][] = [];

  return (
    nextCards: (Rect & { id: string })[],
    connections: RoutingConnection[],
    obstacleIndex?: ReturnType<typeof createObstacleIndex>,
  ) => {
    const next = new Map(nextCards.map((r) => [r.id, { ...r }]));
    const changed: Rect[] = [];
    for (const [id, rect] of cards) {
      const replacement = next.get(id);
      if (!replacement || !sameRect(rect, replacement)) changed.push(rect);
    }
    for (const [id, rect] of next) {
      const old = cards.get(id);
      if (!old || !sameRect(old, rect)) changed.push(rect);
    }
    const retained = connections.map((connection, lane) => {
      const old = cache.get(connection.key);
      return old &&
        old.lane === lane &&
        samePort(old.start, connection.start) &&
        samePort(old.end, connection.end) &&
        (!changed.length ||
          (old.points.length && !changed.some((r) => overlaps(old.bounds, r))))
        ? old
        : undefined;
    });
    if (retained.length === result.length && retained.every(Boolean)) {
      cards = next;
      return result;
    }
    // Reserve retained corridors before routing changed connections, so the
    // congestion penalty still separates lines from the untouched routes.
    const previous = retained.flatMap((route) => (route ? [route.points] : []));
    const congestion = createCongestionIndex(previous);
    const updated = new Map<string, CachedRoute>();
    const obstacles = obstacleIndex ?? createObstacleIndex(nextCards);
    const routes = connections.map((connection, lane) => {
      let route = retained[lane];
      if (!route) {
        const points = routeEdge(
          connection.start,
          connection.end,
          nextCards,
          previous,
          lane,
          obstacles,
          congestion,
        );
        route = {
          ...connection,
          start: { ...connection.start },
          end: { ...connection.end },
          lane,
          points,
          bounds: points.length
            ? bounds(points)
            : { x: 0, y: 0, width: 0, height: 0 },
        };
        congestion.add(points);
      }
      updated.set(connection.key, route);
      return route.points;
    });
    cards = next;
    cache = updated;
    if (
      routes.length !== result.length ||
      routes.some((points, i) => points !== result[i])
    )
      result = routes;
    return result;
  };
}
