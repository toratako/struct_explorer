import type { View, Workspace } from "../../types.ts";
import { NODE_WIDTH } from "../../workspace/graph.ts";

export function createSemanticZoom(
  cards: Map<string, HTMLElement>,
  canvas: HTMLElement,
) {
  let overview = false;
  let labelZoom = 1;
  let updating = false;
  let settle: number | undefined;
  let local = new Set<HTMLElement>();

  const title = (card: HTMLElement) =>
    card.firstElementChild as HTMLButtonElement;
  function update(
    view: View,
    state: Workspace | undefined,
    width: number,
    height: number,
    moving: boolean,
  ) {
    if (!state) return;
    const { zoom, x, y } = view;
    const next = overview ? zoom < 0.55 : zoom < 0.45;
    const modeChanged = next !== overview;
    if (!next && !modeChanged) return;

    updating = true;
    const focused =
      document.activeElement?.closest<HTMLElement>(".struct-node");
    overview = next;
    if (modeChanged) canvas.classList.toggle("overview-mode", overview);
    if (overview) {
      clearTimeout(settle);
      const previousZoom = labelZoom;
      if (modeChanged || !moving || Math.abs(zoom / labelZoom - 1) * 14 >= 1)
        labelZoom = zoom;
      else if (labelZoom !== zoom) {
        settle = window.setTimeout(() => {
          labelZoom = zoom;
          for (const card of local)
            title(card).style.setProperty("--overview-zoom", String(zoom));
        }, 100);
      }
      // Positions are already available in world coordinates. Only the top
      // of a card contains title text; its body is covered by the same button.
      const left = (-x - width / 4) / zoom - NODE_WIDTH;
      const right = (width * 1.25 - x) / zoom;
      const top = (-y - height / 4 - 70) / zoom;
      const bottom = (height * 1.25 - y) / zoom;
      const visible = new Set<HTMLElement>();
      for (const node of state.nodes) {
        if (node.x < left || node.x > right || node.y < top || node.y > bottom)
          continue;
        const card = cards.get(node.type);
        if (card) visible.add(card);
      }
      if (focused) visible.add(focused);
      for (const card of visible) {
        if (!local.has(card) || previousZoom !== labelZoom)
          title(card).style.setProperty("--overview-zoom", String(labelZoom));
      }
      local = visible;
    } else {
      clearTimeout(settle);
      local.clear();
    }
    if (modeChanged && focused)
      (overview
        ? title(focused)
        : focused.querySelector<HTMLElement>(".node-select")!
      )?.focus({ preventScroll: true });
    updating = false;
  }
  return {
    update,
    get overview() {
      return overview;
    },
    get updating() {
      return updating;
    },
  };
}
