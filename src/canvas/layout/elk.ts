import type { ElkNode } from "elkjs/lib/elk-api.js";
import type { AdvancedLayoutMethod } from "./methods.ts";
import type { Point } from "../../types.ts";

export interface LayoutInput {
  method: AdvancedLayoutMethod;
  nodes: { id: string; width: number; height: number }[];
  edges: { from: string; to: string }[];
  aspectRatio: number;
}

const strategies = {
  "network-simplex": "NETWORK_SIMPLEX",
  "coffman-graham": "COFFMAN_GRAHAM",
  "longest-path": "LONGEST_PATH",
};
export function createElkGraph(input: LayoutInput): ElkNode {
  for (const node of input.nodes)
    if (
      !Number.isFinite(node.width) ||
      !Number.isFinite(node.height) ||
      node.width <= 0 ||
      node.height <= 0
    )
      throw new Error(`Missing node size: ${node.id}`);
  const ids = new Set(input.nodes.map((node) => node.id));
  return {
    id: "workspace",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.randomSeed": "1",
      "elk.aspectRatio": String(Math.max(0.25, Math.min(4, input.aspectRatio))),
      "elk.padding": "[top=40,left=40,bottom=40,right=40]",
      "elk.spacing.nodeNode": "60",
      "elk.spacing.componentComponent": "100",
      "elk.layered.spacing.nodeNodeBetweenLayers": "120",
      "elk.layered.layering.strategy": strategies[input.method],
      "elk.layered.layering.coffmanGraham.layerBound": "4",
      "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
      // Compact each bounded layer instead of stretching a tall staircase to
      // straighten long edges. Network Simplex instead optimizes edge lengths.
      "elk.layered.nodePlacement.strategy":
        input.method === "coffman-graham"
          ? "SIMPLE"
          : input.method === "network-simplex"
            ? "NETWORK_SIMPLEX"
            : "BRANDES_KOEPF",
    },
    children: input.nodes.map((node) => ({ ...node })),
    edges: input.edges
      .filter((edge) => ids.has(edge.from) && ids.has(edge.to))
      .map((edge, i) => ({
        id: `edge-${i}`,
        sources: [edge.from],
        targets: [edge.to],
      })),
  };
}

export function readElkPositions(
  result: ElkNode,
  nodes: LayoutInput["nodes"],
): Map<string, Point> {
  const positions = new Map(result.children?.map((node) => [node.id, node]));
  return new Map(
    nodes.map(({ id }) => {
      const node = positions.get(id);
      if (!node || !Number.isFinite(node.x) || !Number.isFinite(node.y))
        throw new Error(`Missing layout position: ${id}`);
      return [id, { x: node.x!, y: node.y! }];
    }),
  );
}
