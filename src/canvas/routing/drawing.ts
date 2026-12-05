import type { Point, Rect } from "../../types.ts";
import { createObstacleIndex } from "./obstacles.ts";
import { roundedPoints } from "./path.ts";
import { describePath, type DrawnPath } from "./svg.ts";
import { createEdgeRouter, type RoutingConnection } from "./router.ts";

export interface RoutingScene {
  cards: (Rect & { id: string })[];
  connections: (RoutingConnection & { target: string })[];
}

// Retained routes keep their point array. Reuse the rounded SVG path as well.
export function createPathDrawing() {
  const route = createEdgeRouter();
  const paths = new WeakMap<Point[], DrawnPath>();
  return (scene: RoutingScene) => {
    const obstacles = createObstacleIndex(scene.cards);
    return route(scene.cards, scene.connections, obstacles).map((points) => {
      let path = paths.get(points);
      if (path === undefined) {
        path = describePath(roundedPoints(points, obstacles));
        paths.set(points, path);
      }
      return path;
    });
  };
}
