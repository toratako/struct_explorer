import type { Edge, GraphNode, Point } from "../../types.ts";
import { NODE_WIDTH } from "../../workspace/graph.ts";

// Collapse cycles before ranking, then pack each connected group by measured height.
// The input/creation order remains unchanged; only positions are returned.
export function layoutNodes(
  nodes: GraphNode[],
  edges: Edge[],
  heights: Map<string, number>,
  aspectRatio = 1,
) {
  const ids = nodes.map((n) => n.type),
    order = new Map(ids.map((id, i) => [id, i]));
  const outgoing = new Map(ids.map((id) => [id, new Set<string>()]));
  const incoming = new Map(ids.map((id) => [id, new Set<string>()]));
  for (const e of edges) {
    if (!outgoing.has(e.from) || !outgoing.has(e.to)) continue;
    outgoing.get(e.from)!.add(e.to);
    incoming.get(e.to)!.add(e.from);
  }
  for (const id of ids) {
    if (!Number.isFinite(heights.get(id)!) || heights.get(id)! <= 0)
      throw new Error(`Missing node height: ${id}`);
  }
  let nextIndex = 0;
  const indexes = new Map<string, number>(),
    low = new Map<string, number>(),
    stack: string[] = [],
    onStack = new Set<string>();
  let componentCount = 0;
  const componentOf = new Map<string, number>();
  function visit(id: string) {
    indexes.set(id, nextIndex);
    low.set(id, nextIndex++);
    stack.push(id);
    onStack.add(id);
    for (const to of outgoing.get(id)!) {
      if (!indexes.has(to)) {
        visit(to);
        low.set(id, Math.min(low.get(id)!, low.get(to)!));
      } else if (onStack.has(to))
        low.set(id, Math.min(low.get(id)!, indexes.get(to)!));
    }
    if (low.get(id)! === indexes.get(id)!) {
      let current: string;
      do {
        current = stack.pop()!;
        onStack.delete(current);
        componentOf.set(current, componentCount);
      } while (current !== id);
      componentCount++;
    }
  }
  for (const id of ids) if (!indexes.has(id)) visit(id);

  const next = Array.from({ length: componentCount }, () => new Set<number>()),
    indegree = new Array<number>(componentCount).fill(0),
    rank = new Array<number>(componentCount).fill(0);
  for (const [from, targets] of outgoing)
    for (const to of targets) {
      const a = componentOf.get(from)!,
        b = componentOf.get(to)!;
      if (a !== b && !next[a].has(b)) {
        next[a].add(b);
        indegree[b]++;
      }
    }
  const queue: number[] = [];
  for (let i = 0; i < componentCount; i++) if (!indegree[i]) queue.push(i);
  for (let i = 0; i < queue.length; i++)
    for (const target of next[queue[i]]) {
      rank[target] = Math.max(rank[target], rank[queue[i]] + 1);
      if (--indegree[target] === 0) queue.push(target);
    }

  const remaining = new Set(ids),
    positions = new Map<string, Point>(),
    groups: { ids: string[]; top: number; width: number; height: number }[] =
      [];
  let top = 40;
  for (const root of ids) {
    if (!remaining.has(root)) continue;
    const group = [root];
    remaining.delete(root);
    for (let i = 0; i < group.length; i++)
      for (const adjacent of [
        ...outgoing.get(group[i])!,
        ...incoming.get(group[i])!,
      ]) {
        if (remaining.delete(adjacent)) group.push(adjacent);
      }
    group.sort((a, b) => order.get(a)! - order.get(b)!);
    const layers: string[][] = [];
    for (const id of group)
      (layers[rank[componentOf.get(id)!]] ??= []).push(id);
    // Only multi-card layers can change order during crossing minimization.
    if (layers.length > 1 && layers.some((layer) => layer.length > 1)) {
      const row = new Map<string, number>();
      for (const layer of layers) layer.forEach((id, i) => row.set(id, i));
      const scores = new Map<string, number>();
      for (let sweep = 0; sweep < 2; sweep++) {
        let changed = false;
        for (const forward of [true, false]) {
          const neighbours = forward ? incoming : outgoing;
          for (let i = 0; i < layers.length; i++) {
            const level = forward ? i : layers.length - i - 1;
            const layer = layers[level];
            if (layer.length < 2) continue;
            for (const id of layer) {
              let sum = 0,
                count = 0;
              for (const other of neighbours.get(id)!) {
                if (rank[componentOf.get(other)!] === level) continue;
                sum += row.get(other)!;
                count++;
              }
              scores.set(id, count ? sum / count : row.get(id)!);
            }
            layer.sort(
              (a, b) =>
                scores.get(a)! - scores.get(b)! ||
                order.get(a)! - order.get(b)!,
            );
            layer.forEach((id, i) => {
              if (row.get(id) !== i) changed = true;
              row.set(id, i);
            });
          }
        }
        if (!changed) break;
      }
    }
    const totals = layers.map(
      (layer) =>
        layer.reduce((sum, id) => sum + heights.get(id)!, 0) +
        Math.max(0, layer.length - 1) * 60,
    );
    const height = Math.max(...totals);
    layers.forEach((layer, level) => {
      let y = top + (height - totals[level]) / 2;
      for (const id of layer) {
        positions.set(id, { x: 40 + level * (NODE_WIDTH + 120), y });
        y += heights.get(id)! + 60;
      }
    });
    groups.push({
      ids: group,
      top,
      width: (layers.length - 1) * (NODE_WIDTH + 120) + NODE_WIDTH,
      height,
    });
    top += height + 100;
  }
  if (groups.length > 1) {
    const area = groups.reduce(
      (sum, g) => sum + (g.width + 120) * (g.height + 100),
      0,
    );
    const targetWidth = Math.max(
      ...groups.map((g) => g.width),
      Math.sqrt(area * Math.max(0.25, Math.min(4, aspectRatio))),
    );
    let x = 40,
      y = 40,
      rowHeight = 0;
    for (const group of groups) {
      if (x > 40 && x + group.width > targetWidth + 40) {
        x = 40;
        y += rowHeight + 100;
        rowHeight = 0;
      }
      for (const id of group.ids) {
        const p = positions.get(id)!;
        p.x += x - 40;
        p.y += y - group.top;
      }
      x += group.width + 120;
      rowHeight = Math.max(rowHeight, group.height);
    }
  }
  return positions;
}
