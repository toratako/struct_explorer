import type { Selection, View } from "../types.ts";

export interface FocusLocation {
  focus: Selection | null;
  selection: Selection | null;
  view: View;
}

function sameLocation(a: FocusLocation, b: FocusLocation) {
  return (
    a.focus?.type === b.focus?.type &&
    a.focus?.field === b.focus?.field &&
    a.selection?.type === b.selection?.type &&
    a.selection?.field === b.selection?.field &&
    a.view.x === b.view.x &&
    a.view.y === b.view.y &&
    a.view.zoom === b.view.zoom
  );
}

// Only explicit visits add entries. Panning updates the location supplied on
// departure, so Back restores the view the user actually left.
export function createFocusHistory() {
  let back: FocusLocation[] = [],
    forward: FocusLocation[] = [];
  return {
    record(before: FocusLocation, after: FocusLocation) {
      if (sameLocation(before, after)) return;
      back.push(structuredClone(before));
      if (back.length > 100) back.shift();
      forward = [];
    },
    travel(direction: -1 | 1, current: FocusLocation) {
      const source = direction === -1 ? back : forward;
      const destination = direction === -1 ? forward : back;
      const location = source.pop();
      if (!location) return;
      destination.push(structuredClone(current));
      return location;
    },
    prune(valid: (location: FocusLocation) => boolean) {
      back = back.filter(valid);
      forward = forward.filter(valid);
    },
    reset() {
      back = [];
      forward = [];
    },
    get canBack() {
      return back.length > 0;
    },
    get canForward() {
      return forward.length > 0;
    },
  };
}
