import { createPathDrawing, type RoutingScene } from "./drawing.ts";
import type { DrawnPath } from "./svg.ts";

export interface SceneUpdates {
  cardUpdates: [number, RoutingScene["cards"][number]][];
  linkUpdates: [number, RoutingScene["connections"][number]][];
}

export type RouteReply = DrawnPath[] | { updates: [number, DrawnPath][] };

const draw = createPathDrawing();
let scene: RoutingScene, previous: DrawnPath[];
self.onmessage = ({ data }: MessageEvent<RoutingScene | SceneUpdates>) => {
  if ("cards" in data) {
    scene = data;
    previous = draw(scene);
    self.postMessage(previous);
    return;
  }
  for (const [index, card] of data.cardUpdates) scene.cards[index] = card;
  for (const [index, link] of data.linkUpdates) scene.connections[index] = link;
  const paths = draw(scene);
  const updates: [number, DrawnPath][] = [];
  paths.forEach((path, i) => {
    if (path !== previous[i]) updates.push([i, path]);
  });
  previous = paths;
  self.postMessage({ updates } satisfies RouteReply);
};
