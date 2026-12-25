import { fieldKey, type FieldKey } from "../../catalog/lookup.ts";
import { $ } from "../../ui/dom.ts";

interface CardSize {
  height: number;
  header?: number;
  centers: Map<string, number>;
}

// Page containment makes the page the row's offset parent. The rest of the
// canvas uses coordinates relative to the inner edge of the card.
export function fieldTop(row: HTMLElement) {
  const parent = row.offsetParent;
  return (
    row.offsetTop +
    (parent instanceof HTMLElement && parent.classList.contains("field-page")
      ? parent.offsetTop
      : 0)
  );
}

export function createCardGeometry(
  nodeElements: Map<string, HTMLElement>,
  fieldElements: Map<FieldKey, HTMLButtonElement>,
  onResize: () => void,
) {
  const geometry = new WeakMap<HTMLElement, CardSize>();

  function measurements(card: HTMLElement) {
    let size = geometry.get(card);
    if (!size) {
      size = { height: card.offsetHeight, centers: new Map() };
      geometry.set(card, size);
    }
    return size;
  }

  // Publish intrinsic sizes after ResizeObserver delivery. Enabling
  // containment inside its callback can start another layout in that delivery.
  const pending = new Map<HTMLElement, number>();
  let frame = 0;
  function publishSizes() {
    frame = 0;
    const pageHeights = new Map<HTMLElement, string>();
    for (const card of pending.keys())
      for (const page of card.querySelectorAll<HTMLElement>(".field-page"))
        pageHeights.set(page, getComputedStyle(page).height);
    for (const [page, height] of pageHeights)
      page.style.containIntrinsicBlockSize = height;
    for (const [card, height] of pending) {
      card.style.containIntrinsicBlockSize = `${height}px`;
      card.classList.add("measured");
    }
    pending.clear();
  }

  const nodeSizeObserver = new ResizeObserver((entries) => {
    for (const entry of entries) {
      const card = entry.target as HTMLElement;
      pending.set(card, entry.contentRect.height);
      // The first delivery can follow a synchronous layout or port read.
      // Retain that measurement if the card is still its original size.
      if (
        card.classList.contains("measured") ||
        geometry.get(card)?.height !==
          Math.round(entry.borderBoxSize[0].blockSize)
      )
        geometry.delete(card);
    }
    onResize();
    if (!frame) frame = requestAnimationFrame(publishSizes);
  });

  function unobserve(card: HTMLElement) {
    pending.delete(card);
    nodeSizeObserver.unobserve(card);
  }

  function measureCard(card: HTMLElement) {
    geometry.delete(card);
    card.classList.remove("measured");
    unobserve(card);
    nodeSizeObserver.observe(card);
  }

  function remeasure() {
    for (const card of nodeElements.values()) measureCard(card);
  }
  $("#theme").addEventListener("change", remeasure);
  document.fonts.addEventListener("loadingdone", remeasure);

  return {
    measureCard,
    unobserve,
    height: (type: string) => measurements(nodeElements.get(type)!).height,
    headerHeight(type: string) {
      const card = nodeElements.get(type)!;
      return (measurements(card).header ??=
        card.querySelector<HTMLElement>(".node-header")!.offsetHeight);
    },
    fieldCenter(type: string, field: string) {
      const row = fieldElements.get(fieldKey(type, field));
      if (!row) return;
      const { centers } = measurements(nodeElements.get(type)!);
      let center = centers.get(field);
      if (center === undefined) {
        center = fieldTop(row) + row.offsetHeight / 2;
        centers.set(field, center);
      }
      return center;
    },
  };
}
