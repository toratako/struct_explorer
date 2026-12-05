import type { RecordMap, TypeRecord } from "../../types.ts";
import { $, closest } from "../../ui/dom.ts";
import { bytes, fieldType, h, hex, offset } from "../../ui/format.ts";

export function createFieldPreview(
  getTarget: (
    row: HTMLElement,
  ) =>
    | { record: TypeRecord; records: RecordMap; showReserved: boolean }
    | undefined,
) {
  const popover = $("#field-preview");
  const nodes = $("#nodes");
  let anchor: HTMLElement | null = null;
  let showTimer: number | undefined;
  let closeTimer: number | undefined;
  let appendMore: (() => void) | undefined;
  const isOpen = () => popover.matches(":popover-open");

  function close() {
    if (!anchor) return;
    clearTimeout(showTimer);
    clearTimeout(closeTimer);
    showTimer = undefined;
    closeTimer = undefined;
    appendMore = undefined;
    if (isOpen()) {
      popover.hidePopover();
      popover.replaceChildren();
    }
    anchor.removeAttribute("aria-describedby");
    anchor = null;
  }

  function position(icon: HTMLElement) {
    popover.style.removeProperty("max-height");
    const rect = icon.getBoundingClientRect();
    const width = popover.offsetWidth;
    let x = rect.right + 8;
    let y = rect.top;
    if (x + width > innerWidth - 8) {
      x = rect.left - width - 8;
      if (x < 8) {
        // On narrow screens, leave the trigger exposed above or below the preview.
        const below = innerHeight - rect.bottom - 16;
        const above = rect.top - 16;
        popover.style.maxHeight = `${Math.min(480, Math.max(below, above))}px`;
        x = rect.right - width;
        y =
          below >= above
            ? rect.bottom + 8
            : rect.top - popover.offsetHeight - 8;
      }
    }
    popover.style.left = `${Math.max(8, Math.min(x, innerWidth - width - 8))}px`;
    popover.style.top = `${Math.max(8, Math.min(y, innerHeight - popover.offsetHeight - 8))}px`;
  }

  function open(row: HTMLElement) {
    clearTimeout(closeTimer);
    if (anchor === row && (isOpen() || showTimer !== undefined)) return;
    close();
    anchor = row;
    showTimer = setTimeout(() => {
      showTimer = undefined;
      const target = getTarget(row);
      const icon = row.querySelector<HTMLElement>(".field-expand");
      if (!row.isConnected || !target || !icon) return close();
      const { record, records, showReserved } = target;
      const headings =
        record.kind === "enum"
          ? "<th>Value</th><th>Name</th>"
          : "<th>Offset</th><th>Field</th>";
      popover.dataset.kind = record.kind;
      popover.innerHTML = `<header><span class="field-preview-kind">${record.kind.toUpperCase()}</span><h2 id="field-preview-title">${h(record.name)}</h2><div class="field-preview-meta"><span>${bytes(record.size)}</span><span>align ${record.align ?? "—"}</span></div></header><table><thead class="sr-only"><tr>${headings}</tr></thead><tbody></tbody></table>`;
      const body = popover.querySelector("tbody")!;
      const total =
        record.kind === "enum" ? record.values.length : record.fields.length;
      let next = 0;
      function appendPage() {
        const rows: string[] = [];
        while (next < total && rows.length < 32) {
          const index = next++;
          if (record.kind === "enum") {
            const value = record.values[index];
            rows.push(
              `<tr><td>${hex(value.value)}</td><th scope="row">${h(value.name)}</th></tr>`,
            );
          } else {
            const field = record.fields[index];
            if (!showReserved && field.reserved) continue;
            rows.push(
              `<tr><td>${offset(field)}</td><th scope="row">${h(field.name)}<span class="field-preview-type">${fieldType(field, records)}${field.bitfield ? ` : ${field.sizeBits}` : ""}</span></th></tr>`,
            );
          }
        }
        body.insertAdjacentHTML("beforeend", rows.join(""));
        if (next === total) appendMore = undefined;
      }
      appendMore = appendPage;
      appendPage();
      row.setAttribute("aria-describedby", popover.id);
      popover.showPopover();
      popover.scrollTop = 0;
      position(icon);
    }, 250);
  }

  function keepOpen() {
    return (
      popover.matches(":hover") ||
      anchor?.querySelector(".field-expand:hover") ||
      (document.activeElement === anchor && anchor?.matches(":focus-visible"))
    );
  }

  function leave() {
    if (!anchor || keepOpen()) return;
    clearTimeout(showTimer);
    showTimer = undefined;
    clearTimeout(closeTimer);
    closeTimer = setTimeout(() => {
      if (!keepOpen()) close();
    }, 150);
  }

  nodes.addEventListener("pointerover", (event) => {
    if (event.pointerType === "touch" || event.buttons) return;
    const icon = closest(event, ".field-expand");
    const row = icon?.closest<HTMLElement>("[data-owner][data-field]");
    if (row) open(row);
  });
  nodes.addEventListener("pointerout", (event) => {
    const icon = closest(event, ".field-expand");
    if (
      icon &&
      !(
        event.relatedTarget instanceof Node &&
        icon.contains(event.relatedTarget)
      )
    )
      leave();
  });
  popover.addEventListener("scroll", () => {
    if (
      appendMore &&
      popover.scrollHeight - popover.scrollTop <= popover.clientHeight * 2
    )
      appendMore();
  });
  popover.addEventListener("pointerenter", () => clearTimeout(closeTimer));
  popover.addEventListener("pointerleave", leave);
  // Run after the canvas has revealed a keyboard-focused row.
  document.addEventListener("focusin", (event) => {
    const row = closest(event, "#nodes [data-owner][data-field]");
    if (row?.matches(":focus-visible") && row.querySelector(".field-expand"))
      open(row);
  });
  document.addEventListener("focusout", (event) => {
    if (event.target === anchor) leave();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!closest(event, "#field-preview")) close();
  });
  document.addEventListener(
    "keydown",
    (event) => {
      if (event.key === "Escape" && anchor) {
        if (isOpen()) {
          event.preventDefault();
          event.stopPropagation();
        }
        close();
      } else if (
        isOpen() &&
        event.target === anchor &&
        ["PageDown", "PageUp"].includes(event.key)
      ) {
        event.preventDefault();
        event.stopPropagation();
        popover.scrollTop +=
          popover.clientHeight * (event.key === "PageDown" ? 1 : -1);
      }
    },
    { capture: true },
  );
  window.addEventListener("resize", close);
  window.addEventListener("blur", close);
  return { close };
}
