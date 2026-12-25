import type { GraphNode, Workspace } from "../../types.ts";
import { fieldKey } from "../../catalog/lookup.ts";
import { NODE_WIDTH } from "../../workspace/graph.ts";
import type { RoutingScene } from "./drawing.ts";

interface CardGeometry {
  height(type: string): number;
  fieldCenter(type: string, field: string): number | undefined;
  headerHeight(type: string): number;
}

// Topology and field offsets are stable for the duration of a drag. A resize,
// expansion, or filter change takes the full render path and measures them again.
export function createRoutingScene(state: Workspace, geometry: CardGeometry) {
  const cards = (state.edges.length ? state.nodes : []).map((node) => ({
    id: node.type,
    x: node.x,
    y: node.y,
    width: NODE_WIDTH,
    height: geometry.height(node.type),
  }));
  const byId = new Map(cards.map((card, index) => [card.id, index]));
  const incoming = cards.map((): number[] => []);
  const targets = cards.map(() => new Set<number>());
  const fields = state.edges.flatMap((edge) => {
    const from = byId.get(edge.from);
    const to = byId.get(edge.to);
    const row = geometry.fieldCenter(edge.from, edge.field);
    return from === undefined || to === undefined || row === undefined
      ? []
      : [{ edge, from, to, row }];
  });
  const connections = fields.map(({ edge, from, to }, i) => {
    incoming[to].push(i);
    targets[from].add(to);
    return {
      key: fieldKey(edge.from, edge.field),
      target: edge.to,
      start: { x: 0, y: 0, side: 1 },
      end: { x: 0, y: 0, side: 1 },
    };
  });
  const scene: RoutingScene = { cards, connections };
  const headerHeights = cards.map((card, i) =>
    incoming[i].length ? geometry.headerHeight(card.id) : 0,
  );

  // All sources entering one side share its header. A moved source can
  // reorder other sources' slots, including on the opposite side.
  function updateTarget(target: number, changed?: Set<number>) {
    const to = cards[target];
    const left: number[] = [],
      right: number[] = [];
    for (const index of incoming[target]) {
      const { from: source, row } = fields[index];
      const from = cards[source];
      const side = to.x >= from.x ? 1 : -1;
      const x = from.x + (side === 1 ? from.width : 0),
        y = from.y + row;
      const link = connections[index];
      if (
        link.start.x !== x ||
        link.start.y !== y ||
        link.start.side !== side
      ) {
        link.start = { x, y, side };
        changed?.add(index);
      }
      const overlap =
        Math.min(from.x + from.width, to.x + to.width) > Math.max(from.x, to.x);
      const targetSide = overlap ? side : -side;
      (targetSide < 0 ? left : right).push(index);
    }
    const headerHeight = headerHeights[target];
    const portTop = Math.min(34, headerHeight / 3);
    const portSpan = Math.min(64, headerHeight - portTop - 8);
    function assign(group: number[], side: number) {
      group.sort(
        (a, b) =>
          connections[a].start.y - connections[b].start.y ||
          fields[a].edge.field.localeCompare(fields[b].edge.field),
      );
      group.forEach((index, i) => {
        const link = connections[index];
        const x = to.x + (side === 1 ? to.width : 0);
        const y = to.y + portTop + (portSpan * (i + 1)) / (group.length + 1);
        if (link.end.x !== x || link.end.y !== y || link.end.side !== side) {
          link.end = { x, y, side };
          changed?.add(index);
        }
      });
    }
    assign(left, -1);
    assign(right, 1);
  }
  incoming.forEach((links, i) => {
    if (links.length) updateTarget(i);
  });

  return {
    scene,
    fields,
    move(node: GraphNode) {
      const index = byId.get(node.type);
      if (index === undefined) return;
      const card = cards[index];
      if (card.x === node.x && card.y === node.y) return;
      card.x = node.x;
      card.y = node.y;
      const changed = new Set<number>();
      for (const target of targets[index]) updateTarget(target, changed);
      if (!targets[index].has(index) && incoming[index].length)
        updateTarget(index, changed);
      // Even an isolated card can obstruct a previously clear route.
      return { card: index, links: changed };
    },
  };
}
