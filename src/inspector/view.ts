import type { InspectorContext, Selection } from "../types.ts";
import { findField } from "../catalog/lookup.ts";
import { $, closest } from "../ui/dom.ts";
import { createInspectorPane } from "./pane.ts";
import type { InspectorTab } from "./extensions.ts";
import type { EmbeddingStep } from "../catalog/embedding.ts";

interface InspectorOptions {
  onInspectField: (id: string) => void;
  onOpenTarget: (type: string) => void;
  onOpenType: (type: string) => void;
  onOpenPath: (path: EmbeddingStep[]) => void;
  onHover: (selection: Selection | null) => void;
}

export function createInspector({
  onInspectField,
  onOpenTarget,
  onOpenType,
  onOpenPath,
  onHover,
}: InspectorOptions) {
  const panel = $("#inspector-panel");
  const fieldSection = $("#inspector-field");
  const typeContent = $("#inspector-content");
  const typePane = createInspectorPane(
    $("#selection-summary"),
    $("#inspector-tabs"),
    typeContent,
  );
  const fieldPane = createInspectorPane(
    $("#field-summary"),
    $("#field-tabs"),
    $("#field-content"),
    "field-",
  );
  let selectedType: string | undefined;

  panel.addEventListener("click", (event) => {
    const type = closest(event, "[data-open-type]");
    if (type) onOpenType(type.dataset.openType!);
    const path = closest(event, "[data-embedded-path]");
    if (path)
      onOpenPath(JSON.parse(path.dataset.embeddedPath!) as EmbeddingStep[]);
    const target = closest(event, "[data-open-target]");
    if (target) onOpenTarget(target.dataset.openTarget!);
    const item = closest(event, "[data-inspect-field]");
    if (item) onInspectField(item.dataset.inspectField!);
  });
  function hoverInspectorField(event: Event) {
    const item = closest(event, "[data-inspect-field]");
    onHover(
      item && selectedType
        ? { type: selectedType, field: item.dataset.inspectField! }
        : null,
    );
  }
  typeContent.addEventListener("pointerover", hoverInspectorField);
  typeContent.addEventListener("focusin", hoverInspectorField);
  for (const event of ["pointerleave", "focusout"])
    typeContent.addEventListener(event, () => onHover(null));

  let latest: InspectorContext | undefined;
  function refresh() {
    if (!latest || panel.hidden) return;
    const { records, state } = latest;
    const record = state.selection
      ? records.get(state.selection.type)
      : undefined;
    const field = findField(record, state.selection?.field);
    selectedType = record?.id;
    fieldSection.hidden = !field;
    typePane.render(latest, record);
    fieldPane.render(latest, field ? record : undefined, field);
  }

  return {
    render(context: InspectorContext) {
      latest = context;
      refresh();
    },
    refresh,
    setExtensions(tabs: InspectorTab[]) {
      typePane.setExtensions(tabs.filter((tab) => !tab.fieldOnly));
      fieldPane.setExtensions(tabs);
    },
  };
}
