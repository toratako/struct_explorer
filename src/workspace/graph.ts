import type {
  Dataset,
  Point,
  RecordMap,
  View,
  Workspace,
  Selection,
} from "../types.ts";
import { isLayoutMethod } from "../canvas/layout/methods.ts";
import { fieldKey, findField, recordsById } from "../catalog/lookup.ts";

export const NODE_WIDTH = 400;
export const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value));

export function createState(data: Dataset): Workspace {
  return {
    schemaVersion: 1,
    dataset: data.meta.id,
    commit: data.meta.commit,
    nodes: [],
    edges: [],
    zOrder: [],
    selection: null,
    view: { x: 0, y: 0, zoom: 1 },
    expanded: [],
    showReserved: false,
    autoArrange: false,
    layoutMethod: "standard",
  };
}

export function addType(
  state: Workspace,
  type: string,
  position: Point = { x: 80, y: 80 },
) {
  let node = state.nodes.find((n) => n.type === type);
  if (!node) {
    node = { type, ...position };
    state.nodes.push(node);
    state.zOrder.push(type);
  }
  return node;
}

export function bringToFront(state: Workspace, type: string) {
  if (!state.nodes.some((n) => n.type === type) || state.zOrder.at(-1) === type)
    return false;
  state.zOrder = state.zOrder.filter((id) => id !== type);
  state.zOrder.push(type);
  return true;
}

export function expandField(
  state: Workspace,
  records: RecordMap,
  from: string,
  fieldId: string | null,
  choice?: string,
) {
  const source = state.nodes.find((n) => n.type === from);
  const field = findField(records.get(from), fieldId);
  const target = choice ?? field?.target;
  if (
    !source ||
    !field ||
    !target ||
    !records.has(target) ||
    (field.target !== target && !field.targetVariants?.includes(target))
  )
    return false;
  addType(state, target, { x: source.x + NODE_WIDTH + 110, y: source.y });
  const edge = state.edges.find((e) => e.from === from && e.field === fieldId);
  if (edge) edge.to = target;
  else state.edges.push({ from, field: field.id, to: target });
  return true;
}

export function removeType(state: Workspace, type: string) {
  removeTypes(state, new Set([type]));
}

export function removeTypeWithChildren(state: Workspace, type: string) {
  if (!state.nodes.some((node) => node.type === type)) return;
  const children = new Map<string, string[]>();
  for (const { from, to } of state.edges) {
    const targets = children.get(from) ?? [];
    targets.push(to);
    children.set(from, targets);
  }
  const branch = new Set([type]),
    queue = [type];
  for (const from of queue)
    for (const to of children.get(from) ?? []) {
      if (branch.has(to)) continue;
      branch.add(to);
      queue.push(to);
    }

  // Keep shared descendants and their dependencies. A link back to the selected
  // root must not retain the root or the private branches reachable through it.
  const retained = new Set<string>();
  for (const { from, to } of state.edges)
    if (!branch.has(from) && branch.has(to) && to !== type) retained.add(to);
  const shared = [...retained];
  for (const from of shared)
    for (const to of children.get(from) ?? []) {
      if (to === type || retained.has(to)) continue;
      retained.add(to);
      shared.push(to);
    }
  removeTypes(state, new Set([...branch].filter((id) => !retained.has(id))));
}

function removeTypes(state: Workspace, types: Set<string>) {
  state.nodes = state.nodes.filter((n) => !types.has(n.type));
  state.zOrder = state.zOrder.filter((id) => !types.has(id));
  state.edges = state.edges.filter(
    (e) => !types.has(e.from) && !types.has(e.to),
  );
  state.expanded = state.expanded.filter((id) => !types.has(id));
  if (state.selection && types.has(state.selection.type))
    state.selection = state.nodes[0]
      ? { type: state.nodes[0].type, field: null }
      : null;
}

export function openTypeReference(
  state: Workspace,
  records: RecordMap,
  target: string,
  from: string,
  fieldId: string,
) {
  const targetNode = state.nodes.find((node) => node.type === target);
  const field = findField(records.get(from), fieldId);
  if (
    !targetNode ||
    !records.has(target) ||
    !field ||
    (field.target !== target && !field.targetVariants?.includes(target))
  )
    return false;
  addType(state, from, {
    x: targetNode.x - NODE_WIDTH - 80,
    y: targetNode.y,
  });
  expandField(state, records, from, fieldId, target);
  if (!state.expanded.includes(from)) state.expanded.push(from);
  if (field.reserved) state.showReserved = true;
  state.selection = { type: from, field: fieldId };
  return true;
}

// Traverse once, including cycles and shared targets, then let the canvas
// measure and arrange the resulting graph in a single render.
export function expandAll(state: Workspace, records: RecordMap, type: string) {
  if (!state.nodes.some((n) => n.type === type) || !records.has(type))
    return false;
  const nodes = new Set(state.nodes.map((n) => n.type));
  const edges = new Set(state.edges.map((e) => fieldKey(e.from, e.field)));
  const expanded = new Set(state.expanded);
  const visited = new Set([type]),
    queue = [type];
  let changed = false;
  for (const from of queue) {
    if (!expanded.has(from)) {
      expanded.add(from);
      state.expanded.push(from);
      changed = true;
    }
    for (const field of records.get(from)!.fields) {
      const target = field.target;
      if (
        !target ||
        !records.has(target) ||
        (field.reserved && !state.showReserved)
      )
        continue;
      if (!nodes.has(target)) {
        nodes.add(target);
        state.nodes.push({ type: target, x: 0, y: 0 });
        state.zOrder.push(target);
        changed = true;
      }
      const key = fieldKey(from, field.id);
      if (!edges.has(key)) {
        edges.add(key);
        state.edges.push({ from, field: field.id, to: target });
        changed = true;
      }
      if (!visited.has(target)) {
        visited.add(target);
        queue.push(target);
      }
    }
  }
  return changed;
}

export function clearTypes(state: Workspace) {
  state.nodes = [];
  state.edges = [];
  state.zOrder = [];
  state.expanded = [];
  state.selection = null;
}

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const isString = (value: unknown): value is string => typeof value === "string";
const finite = (value: unknown): value is number =>
  typeof value === "number" &&
  Number.isFinite(value) &&
  Math.abs(value) <= 1000000;

export function validateState(input: unknown, data: Dataset): Workspace {
  function invalid(): never {
    throw new Error("Workspace file format, version, or types do not match.");
  }
  if (
    !isObject(input) ||
    input.schemaVersion !== 1 ||
    input.dataset !== data.meta.id ||
    input.commit !== data.meta.commit ||
    !Array.isArray(input.nodes) ||
    input.nodes.length > 1000 ||
    !Array.isArray(input.edges) ||
    input.edges.length > 10000 ||
    !Array.isArray(input.expanded) ||
    typeof input.showReserved !== "boolean" ||
    typeof input.autoArrange !== "boolean" ||
    !isLayoutMethod(input.layoutMethod)
  )
    invalid();
  const records = recordsById(data);
  const ids = new Set<string>();
  const nodes = input.nodes.map((n: unknown) => {
    if (
      !isObject(n) ||
      !isString(n.type) ||
      !records.has(n.type) ||
      ids.has(n.type) ||
      !finite(n.x) ||
      !finite(n.y)
    )
      invalid();
    ids.add(n.type);
    return { type: n.type, x: n.x, y: n.y };
  });
  const expanded = input.expanded;
  if (
    new Set(expanded).size !== expanded.length ||
    !expanded.every((id: unknown) => isString(id) && ids.has(id))
  )
    invalid();
  const zOrder = input.zOrder;
  if (
    !Array.isArray(zOrder) ||
    zOrder.length !== nodes.length ||
    new Set(zOrder).size !== nodes.length ||
    !zOrder.every((id: unknown) => isString(id) && ids.has(id))
  )
    invalid();
  const edgeKeys = new Set<string>();
  const edges = input.edges.map((e: unknown) => {
    if (
      !isObject(e) ||
      !isString(e.from) ||
      !isString(e.field) ||
      !isString(e.to)
    )
      invalid();
    const field = findField(records.get(e.from), e.field);
    if (
      !field ||
      !ids.has(e.from) ||
      !ids.has(e.to) ||
      (field.target !== e.to && !field.targetVariants?.includes(e.to)) ||
      edgeKeys.has(fieldKey(e.from, e.field))
    )
      invalid();
    edgeKeys.add(fieldKey(e.from, e.field));
    return { from: e.from, field: e.field, to: e.to };
  });
  const view = input.view;
  if (
    !isObject(view) ||
    !finite(view.x) ||
    !finite(view.y) ||
    !finite(view.zoom) ||
    view.zoom < 0.15 ||
    view.zoom > 2
  )
    invalid();
  let selection: Selection | null = null;
  if (input.selection !== null) {
    const candidate = input.selection;
    if (!isObject(candidate)) invalid();
    const { type, field } = candidate;
    if (!isString(type) || !ids.has(type)) invalid();
    if (
      field !== null &&
      (!isString(field) || !findField(records.get(type), field))
    )
      invalid();
    selection = { type, field };
  }
  return {
    schemaVersion: 1,
    dataset: data.meta.id,
    commit: data.meta.commit,
    nodes,
    zOrder: [...zOrder],
    edges,
    view: { x: view.x, y: view.y, zoom: view.zoom },
    selection,
    expanded: [...expanded],
    showReserved: input.showReserved,
    autoArrange: input.autoArrange,
    layoutMethod: input.layoutMethod,
  };
}

export function zoomAt(view: View, zoom: number, x: number, y: number) {
  const next = clamp(zoom, 0.15, 2);
  const ratio = next / view.zoom;
  return {
    x: x - (x - view.x) * ratio,
    y: y - (y - view.y) * ratio,
    zoom: next,
  };
}
