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

const rowCenter = (row: HTMLElement) => fieldTop(row) + row.offsetHeight / 2;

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
    contain(pending);
    pending.clear();
  }

  function contain(cards: Map<HTMLElement, number>) {
    const pageHeights = new Map<HTMLElement, string>();
    for (const card of cards.keys())
      for (const page of card.querySelectorAll<HTMLElement>(".field-page"))
        pageHeights.set(page, getComputedStyle(page).height);
    for (const [page, height] of pageHeights)
      page.style.containIntrinsicBlockSize = height;
    for (const [card, height] of cards) {
      card.style.containIntrinsicBlockSize = `${height}px`;
      card.classList.add("measured");
    }
  }

  const nodeSizeObserver = new ResizeObserver((entries) => {
    let resized = false;
    for (const entry of entries) {
      const card = entry.target as HTMLElement;
      const { height } = entry.contentRect;
      // An intrinsic size can differ from the laid-out one by a rounding step.
      if (
        card.classList.contains("measured") &&
        Math.abs(height - parseFloat(card.style.containIntrinsicBlockSize)) <
          0.1
      )
        continue;
      resized = true;
      pending.set(card, height);
      // The first delivery can follow a synchronous layout or port read.
      // Retain that measurement if the card is still its original size.
      if (
        card.classList.contains("measured") ||
        geometry.get(card)?.height !==
          Math.round(entry.borderBoxSize[0].blockSize)
      )
        geometry.delete(card);
    }
    if (!resized) return;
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

  // Measure prepared cards, then let the browser skip their contents until they
  // are published. No property that rows inherit may change after this, or
  // every card is laid out again.
  function park(cards: Iterable<[HTMLElement, ReadonlySet<string>]>) {
    const heights = new Map<HTMLElement, number>();
    for (const [card] of cards) {
      card.classList.remove("measured");
      card.style.contentVisibility = "";
    }
    for (const [card, connected] of cards) {
      const centers = new Map<string, number>();
      for (const row of card.querySelectorAll<HTMLElement>("[data-field]"))
        if (connected.has(row.dataset.field!))
          centers.set(row.dataset.field!, rowCenter(row));
      geometry.set(card, {
        height: card.offsetHeight,
        header: card.querySelector<HTMLElement>(".node-header")!.offsetHeight,
        centers,
      });
      heights.set(
        card,
        parseFloat(
          getComputedStyle(card.querySelector(".node-detail")!).height,
        ),
      );
    }
    contain(heights);
    for (const card of heights.keys()) card.style.contentVisibility = "hidden";
  }

  function publish(card: HTMLElement) {
    card.style.contentVisibility = "";
    nodeSizeObserver.observe(card);
  }

  let revision = 0;
  function remeasure() {
    revision++;
    for (const card of nodeElements.values()) measureCard(card);
  }
  $("#theme").addEventListener("change", remeasure);
  document.fonts.addEventListener("loadingdone", remeasure);

  return {
    measureCard,
    park,
    publish,
    unobserve,
    // Changes when a theme or font makes every earlier measurement stale.
    get revision() {
      return revision;
    },
    cardHeight: (card: HTMLElement) => measurements(card).height,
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
        center = rowCenter(row);
        centers.set(field, center);
      }
      return center;
    },
  };
}
