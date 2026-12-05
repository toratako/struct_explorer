import type { Selection } from "../../types.ts";
import { $, closest } from "../../ui/dom.ts";

export function createEdgeNavigation({
  hover,
  jump,
}: {
  hover: (field: Selection | null) => void;
  jump: (selection: Selection) => void;
}) {
  const popover = $("#edge-navigation");
  let anchor: SVGElement | null = null;
  const isOpen = () => popover.matches(":popover-open");

  function close(restoreFocus = false) {
    if (!isOpen()) return;
    popover.hidePopover();
    anchor?.setAttribute("aria-expanded", "false");
    hover(null);
    if (restoreFocus)
      (anchor?.isConnected ? anchor : $("#canvas")).focus({
        preventScroll: true,
      });
  }

  function open(edge: SVGElement, point?: { x: number; y: number }) {
    close();
    anchor = edge;
    $("#edge-source-type").textContent = edge.dataset.sourceTypeName!;
    $("#edge-source-type").dataset.kind = edge.dataset.sourceKind!;
    $("#edge-source-field").textContent = `.${edge.dataset.sourceFieldName}`;
    $("#edge-target-name").textContent = edge.dataset.targetName!;
    $("#edge-target-name").dataset.kind = edge.dataset.targetKind!;
    popover.showPopover();
    edge.setAttribute("aria-expanded", "true");
    const bounds = edge.getBoundingClientRect();
    const canvas = $("#canvas").getBoundingClientRect();
    const x = point?.x ?? Math.max(canvas.left, bounds.left) + 12;
    const y = point?.y ?? Math.max(canvas.top, bounds.top) + 12;
    popover.style.left = `${Math.max(8, Math.min(x, innerWidth - popover.offsetWidth - 8))}px`;
    popover.style.top = `${Math.max(8, Math.min(y, innerHeight - popover.offsetHeight - 8))}px`;
    hover({ type: edge.dataset.from!, field: edge.dataset.field! });
    $("#edge-source").focus({ preventScroll: true });
  }

  for (const event of ["pointerover", "focusin"]) {
    $("#edges").addEventListener(event, (event) => {
      const edge = closest<SVGElement>(event, ".edge");
      if (edge) hover({ type: edge.dataset.from!, field: edge.dataset.field! });
    });
  }
  for (const event of ["pointerleave", "focusout"]) {
    $("#edges").addEventListener(event, () => {
      if (!isOpen()) hover(null);
    });
  }
  $("#edges").addEventListener("keydown", (event) => {
    const edge = closest<SVGElement>(event, ".edge");
    if (!edge || !["Enter", " "].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    open(edge);
  });
  popover.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
    }
  });
  popover.addEventListener("click", (event) => {
    const button = closest(event, "button");
    if (!anchor?.isConnected || !button) return;
    const selection =
      button.id === "edge-source"
        ? { type: anchor.dataset.from!, field: anchor.dataset.field! }
        : { type: anchor.dataset.to!, field: null };
    close();
    jump(selection);
  });
  popover.addEventListener("toggle", () => {
    if (!isOpen()) {
      anchor?.setAttribute("aria-expanded", "false");
      hover(null);
    }
  });
  window.addEventListener("resize", () => close());
  return { open, close, isOpen };
}
