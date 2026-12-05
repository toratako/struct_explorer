import type { Bounds } from "../routing/svg.ts";
import type { View } from "../../types.ts";
import { $ } from "../../ui/dom.ts";

// Keep the raster of a large SVG bounded, even if the graph spans thousands
// of viewport widths. Moving this surface also moves its native SVG hit paths.
export function createEdgeViewport(
  onRebase: (bounds: Bounds | undefined) => void,
) {
  const edges = $("#edges");
  const world = $("#edge-world");
  let width = 1,
    height = 1,
    marginX = 0,
    marginY = 0;
  let buffered = false,
    anchor: View | undefined,
    latest: View | undefined;
  let settle: number | undefined;

  function size() {
    marginX = buffered ? Math.ceil(width / 4) : 0;
    marginY = buffered ? Math.ceil(height / 4) : 0;
    const w = width + marginX * 2,
      h = height + marginY * 2;
    edges.style.width = `${w}px`;
    edges.style.height = `${h}px`;
    edges.setAttribute("viewBox", `0 0 ${w} ${h}`);
    anchor = undefined;
  }

  function rebase() {
    if (!latest) return;
    anchor = latest;
    const { x, y, zoom } = anchor;
    onRebase(
      buffered
        ? {
            left: (-x - marginX) / zoom,
            top: (-y - marginY) / zoom,
            right: (width + marginX - x) / zoom,
            bottom: (height + marginY - y) / zoom,
          }
        : undefined,
    );
    world.setAttribute(
      "transform",
      `translate(${x + marginX} ${y + marginY}) scale(${zoom})`,
    );
    edges.style.transform = buffered
      ? `translate(${-marginX}px,${-marginY}px)`
      : "";
  }

  function draw(view: View, edgeCount: number) {
    clearTimeout(settle);
    latest = { ...view };
    // Small layers are cheaper to redraw at their exact scale immediately.
    const bufferEdges = edgeCount >= 64;
    if (buffered !== bufferEdges) {
      buffered = bufferEdges;
      edges.classList.toggle("buffered", buffered);
      size();
    }
    if (!buffered || !anchor) return rebase();

    const ratio = view.zoom / anchor.zoom;
    const dx = view.x - (anchor.x + marginX) * ratio;
    const dy = view.y - (anchor.y + marginY) * ratio;
    if (
      dx > 0 ||
      dy > 0 ||
      dx + (width + 2 * marginX) * ratio < width ||
      dy + (height + 2 * marginY) * ratio < height ||
      ratio < 1 / 1.125 ||
      ratio > 1.125
    )
      return rebase();

    edges.style.transform = `translate(${dx}px,${dy}px) scale(${ratio})`;
    // Settle at the exact stroke width after any zoom, including slider input.
    if (ratio !== 1) settle = window.setTimeout(rebase, 100);
  }

  function resize(w: number, h: number) {
    width = Math.max(1, w);
    height = Math.max(1, h);
    size();
    rebase();
  }
  return { draw, resize };
}
