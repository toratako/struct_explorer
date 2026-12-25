import { $ } from "./dom.ts";

const panels = {
  index: {
    element: "#type-panel",
    toggle: "#toggle-index",
    close: "#close-index",
    openClass: "index-open",
    focus: "#search",
    other: "inspector",
  },
  inspector: {
    element: "#inspector-panel",
    toggle: "#toggle-inspector",
    close: "#close-inspector",
    openClass: "details-open",
    focus: "#inspector-content",
    other: "index",
  },
} as const;
type Panel = keyof typeof panels;

// Own responsive panel visibility, focus and canvas accessibility.
export function createPanels(
  onResize: () => void,
  onInspectorOpen: () => void,
) {
  let resizeFrame = 0;

  function updateCanvasAccess() {
    $(".canvas-pane").inert =
      innerWidth <= 800 &&
      (!$("#type-panel").hidden || !$("#inspector-panel").hidden);
  }

  function setPanel(panel: Panel, open: boolean, focus = true) {
    const { element, toggle, openClass, focus: target, other } = panels[panel];
    if (open && innerWidth <= 800) setPanel(other, false, false);
    const wasHidden = $(element).hidden;
    $(element).hidden = !open;
    $(".workspace").classList.toggle(openClass, open);
    $(toggle).setAttribute("aria-expanded", String(open));
    updateCanvasAccess();
    if (panel === "inspector" && open && wasHidden) onInspectorOpen();
    if (focus) $(open ? target : toggle).focus({ preventScroll: true });
  }

  for (const panel of ["index", "inspector"] as const) {
    const { element, toggle, close } = panels[panel];
    $(toggle).addEventListener("click", () =>
      setPanel(panel, Boolean($(element).hidden)),
    );
    $(close).addEventListener("click", () => setPanel(panel, false));
  }
  new ResizeObserver(() => {
    cancelAnimationFrame(resizeFrame);
    resizeFrame = requestAnimationFrame(() => {
      if (
        innerWidth <= 800 &&
        !$("#type-panel").hidden &&
        !$("#inspector-panel").hidden
      )
        setPanel("index", false, false);
      updateCanvasAccess();
      onResize();
    });
  }).observe($("#canvas"));
  if (innerWidth > 800) {
    setPanel("index", true, false);
    setPanel("inspector", true, false);
  }
  return setPanel;
}
