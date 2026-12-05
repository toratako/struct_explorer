import { $ } from "./dom.ts";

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

  function setPanel(panel: "index" | "inspector", open: boolean, focus = true) {
    const index = panel === "index";
    const element = $(index ? "#type-panel" : "#inspector-panel");
    const button = $(index ? "#toggle-index" : "#toggle-inspector");
    if (open && innerWidth <= 800)
      setPanel(index ? "inspector" : "index", false, false);
    const wasHidden = element.hidden;
    element.hidden = !open;
    $(".workspace").classList.toggle(
      index ? "index-open" : "details-open",
      open,
    );
    button.setAttribute("aria-expanded", String(open));
    updateCanvasAccess();
    if (!index && open && wasHidden) onInspectorOpen();
    if (focus)
      (open ? $(index ? "#search" : "#inspector-content") : button).focus({
        preventScroll: true,
      });
  }

  $("#toggle-index").addEventListener("click", () =>
    setPanel("index", Boolean($("#type-panel").hidden)),
  );
  $("#toggle-inspector").addEventListener("click", () =>
    setPanel("inspector", Boolean($("#inspector-panel").hidden)),
  );
  $("#close-index").addEventListener("click", () => setPanel("index", false));
  $("#close-inspector").addEventListener("click", () =>
    setPanel("inspector", false),
  );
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
