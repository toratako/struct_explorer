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

interface RemoteRouter {
  worker: Worker;
  active?: Request;
  unsent: "scene" | { cards: Set<number>; links: Set<number> };
  paths: DrawnPath[];
  unpainted: "all" | Set<number>;
}

// A worker retains its routing caches across moves. While a calculation is
// running, keep only the newest geometry; pan and zoom never submit a job.
export function createRoutingClient(
  createWorker = () =>
    new Worker(new URL("./worker.ts", import.meta.url), { type: "module" }),
) {
  let local = createPathDrawing();
  let latest: Request | undefined;
  let engine: RemoteRouter | "idle" | "failed" = "idle";

  function stop() {
    if (typeof engine === "string") return;
    engine.worker.terminate();
    engine = "idle";
  }

  function fallback() {
    stop();
    engine = "failed";
    if (latest) latest.paint(local(latest.scene));
  }

  function connect(): RemoteRouter {
    const remote: RemoteRouter = {
      worker: createWorker(),
      unsent: "scene",
      paths: [],
      unpainted: "all",
    };
    const { worker } = remote;
    worker.onmessage = ({ data }: MessageEvent<RouteReply>) => {
      if (engine !== remote) return;
      const completed = remote.active;
      remote.active = undefined;
      if (Array.isArray(data)) {
        remote.paths = data;
        remote.unpainted = "all";
      } else {
        for (const [index, path] of data.updates) {
          remote.paths[index] = path;
          if (remote.unpainted !== "all") remote.unpainted.add(index);
        }
      }
      // Even stale replies establish the baseline for the worker's next
      // delta. Publish accumulated changes only for the latest request.
      if (completed && latest === completed) {
        const changes =
          remote.unpainted === "all"
            ? undefined
            : [...remote.unpainted].sort((a, b) => a - b);
        completed.paint(remote.paths, changes);
        remote.unpainted = new Set();
      } else if (latest) dispatch(latest);
    };
    worker.onerror = (event) => {
      event.preventDefault();
      if (engine === remote) fallback();
    };
    worker.onmessageerror = () => {
      if (engine === remote) fallback();
    };
    return remote;
  }

  function dispatch(request: Request) {
    if (
      engine === "failed" ||
      request.scene.connections.length < BULK_EDGE_COUNT
    ) {
      stop();
      request.paint(local(request.scene));
      return;
    }
    try {
      if (engine === "idle") engine = connect();
      if (engine.active) return;
      engine.active = request;
      const { worker, unsent } = engine;
      if (unsent === "scene") worker.postMessage(request.scene);
      else {
        const { cards, connections } = request.scene;
        worker.postMessage({
          cardUpdates: Array.from(unsent.cards, (i) => [i, cards[i]]),
          linkUpdates: Array.from(unsent.links, (i) => [i, connections[i]]),
        } satisfies SceneUpdates);
      }
      engine.unsent = { cards: new Set(), links: new Set() };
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
      if (typeof engine !== "string") engine.unsent = "scene";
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
      if (typeof engine !== "string" && engine.unsent !== "scene") {
        engine.unsent.cards.add(edits.card);
        for (const index of edits.links) engine.unsent.links.add(index);
      }
      invalidate();
      latest = { scene, paint };
      dispatch(latest);
    },
    clear() {
      stop();
      engine = "idle";
      latest = undefined;
      local = createPathDrawing();
    },
  };
}
