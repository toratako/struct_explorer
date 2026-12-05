import type { RouteReply, SceneUpdates } from "./worker.ts";
import type { DrawnPath } from "./svg.ts";
import { createPathDrawing, type RoutingScene } from "./drawing.ts";

export const BULK_EDGE_COUNT = 96;

function sameGeometry(a: RoutingScene, b: RoutingScene) {
  return (
    a.cards.length === b.cards.length &&
    a.connections.length === b.connections.length &&
    a.cards.every((card, i) => {
      const other = b.cards[i];
      return (
        card.id === other.id &&
        card.x === other.x &&
        card.y === other.y &&
        card.height === other.height &&
        card.width === other.width
      );
    }) &&
    a.connections.every(({ key, target, start, end }, i) => {
      const other = b.connections[i];
      return (
        key === other.key &&
        target === other.target &&
        start.x === other.start.x &&
        start.y === other.start.y &&
        start.side === other.start.side &&
        end.x === other.end.x &&
        end.y === other.end.y &&
        end.side === other.end.side
      );
    })
  );
}

interface Request {
  scene: RoutingScene;
  paint: (paths: DrawnPath[], changes?: number[]) => void;
}

// A worker retains its routing caches across moves. While a calculation is
// running, keep only the newest geometry; pan and zoom never submit a job.
export function createRoutingClient(
  createWorker = () =>
    new Worker(new URL("./worker.ts", import.meta.url), { type: "module" }),
) {
  let local = createPathDrawing();
  let worker: Worker | undefined;
  let failed = false;
  let active: Request | undefined;
  let latest: Request | undefined;
  let sendFullScene = true;
  const movedCards = new Set<number>();
  const movedLinks = new Set<number>();
  let paths: DrawnPath[] = [];
  let unpainted: Set<number> | undefined;

  function stop() {
    worker?.terminate();
    worker = undefined;
    active = undefined;
    paths = [];
    unpainted = undefined;
    movedCards.clear();
    movedLinks.clear();
    sendFullScene = true;
  }

  function fallback() {
    stop();
    failed = true;
    if (latest) latest.paint(local(latest.scene));
  }

  function dispatch(request: Request) {
    if (failed || request.scene.connections.length < BULK_EDGE_COUNT) {
      stop();
      request.paint(local(request.scene));
      return;
    }
    if (active) return;
    try {
      if (!worker) {
        const created = createWorker();
        worker = created;
        created.onmessage = ({ data }: MessageEvent<RouteReply>) => {
          if (worker !== created) return;
          const completed = active;
          active = undefined;
          if (Array.isArray(data)) {
            paths = data;
            unpainted = undefined;
          } else {
            for (const [index, path] of data.updates) {
              paths[index] = path;
              unpainted?.add(index);
            }
          }
          // Even stale replies establish the baseline for the worker's next
          // delta. Publish accumulated changes only for the latest request.
          if (completed && latest === completed) {
            const changes = unpainted
              ? [...unpainted].sort((a, b) => a - b)
              : undefined;
            completed.paint(paths, changes);
            unpainted = new Set();
          } else if (latest) dispatch(latest);
        };
        created.onerror = (event) => {
          event.preventDefault();
          if (worker === created) fallback();
        };
        created.onmessageerror = () => {
          if (worker === created) fallback();
        };
      }
      active = request;
      if (sendFullScene) worker.postMessage(request.scene);
      else {
        const { cards, connections } = request.scene;
        worker.postMessage({
          cardUpdates: Array.from(movedCards, (i) => [i, cards[i]]),
          linkUpdates: Array.from(movedLinks, (i) => [i, connections[i]]),
        } satisfies SceneUpdates);
      }
      movedCards.clear();
      movedLinks.clear();
      sendFullScene = false;
    } catch {
      fallback();
    }
  }

  return {
    request(
      scene: RoutingScene,
      paint: Request["paint"],
      invalidate: () => void,
    ) {
      if (latest && sameGeometry(latest.scene, scene)) return;
      sendFullScene = true;
      invalidate();
      latest = { scene, paint };
      dispatch(latest);
    },
    move(
      scene: RoutingScene,
      edits: { card: number; links: Set<number> },
      paint: Request["paint"],
      invalidate: () => void,
    ) {
      movedCards.add(edits.card);
      for (const index of edits.links) movedLinks.add(index);
      invalidate();
      latest = { scene, paint };
      dispatch(latest);
    },
    clear() {
      stop();
      latest = undefined;
      local = createPathDrawing();
      failed = false;
    },
  };
}
