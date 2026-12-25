import type { RecordMap, TypeRecord } from "../../types.ts";
import { $, closest } from "../../ui/dom.ts";
import { bytes, fieldType, h, hex, offset } from "../../ui/format.ts";

interface OpenPreview {
  phase: "open";
  anchor: HTMLElement;
  appendMore?: () => void;
  closeTimer?: number;
}
type Preview =
  | { phase: "closed" }
  | { phase: "waiting"; anchor: HTMLElement; timer: number }
  | OpenPreview;

export function createFieldPreview(
  getTarget: (
    row: HTMLElement,
  ) =>
    | { record: TypeRecord; records: RecordMap; showReserved: boolean }
    | undefined,
) {
  const popover = $("#field-preview");
  const nodes = $("#nodes");
  let preview: Preview = { phase: "closed" };

  function close() {
    if (preview.phase === "waiting") clearTimeout(preview.timer);
    if (preview.phase === "open") {
      clearTimeout(preview.closeTimer);
      popover.hidePopover();
      popover.replaceChildren();
      preview.anchor.removeAttribute("aria-describedby");
    }
    preview = { phase: "closed" };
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
    if (preview.phase !== "closed" && preview.anchor === row) {
      if (preview.phase === "open") clearTimeout(preview.closeTimer);
      return;
    }
    close();
    const timer = setTimeout(() => {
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
      const opened: OpenPreview = { phase: "open", anchor: row };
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
        opened.appendMore = next === total ? undefined : appendPage;
      }
      appendPage();
      preview = opened;
      row.setAttribute("aria-describedby", popover.id);
      popover.showPopover();
      popover.scrollTop = 0;
      position(icon);
    }, 250);
    preview = { phase: "waiting", anchor: row, timer };
  }

  function keepOpen(anchor: HTMLElement) {
    return (
      popover.matches(":hover") ||
      anchor.querySelector(".field-expand:hover") ||
      (document.activeElement === anchor && anchor.matches(":focus-visible"))
    );
  }

  function leave() {
    if (preview.phase === "closed" || keepOpen(preview.anchor)) return;
    if (preview.phase === "waiting") return close();
    const { anchor } = preview;
    clearTimeout(preview.closeTimer);
    preview.closeTimer = setTimeout(() => {
      if (!keepOpen(anchor)) close();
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
      preview.phase === "open" &&
      popover.scrollHeight - popover.scrollTop <= popover.clientHeight * 2
    )
      preview.appendMore?.();
  });
  popover.addEventListener("pointerenter", () => {
    if (preview.phase === "open") clearTimeout(preview.closeTimer);
  });
  popover.addEventListener("pointerleave", leave);
  // Run after the canvas has revealed a keyboard-focused row.
  document.addEventListener("focusin", (event) => {
    const row = closest(event, "#nodes [data-owner][data-field]");
    if (row?.matches(":focus-visible") && row.querySelector(".field-expand"))
      open(row);
  });
  document.addEventListener("focusout", (event) => {
    if (preview.phase !== "closed" && event.target === preview.anchor) leave();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!closest(event, "#field-preview")) close();
  });
  document.addEventListener(
    "keydown",
    (event) => {
      if (event.key === "Escape") {
        if (preview.phase === "open") {
          event.preventDefault();
          event.stopPropagation();
        }
        close();
      } else if (
        preview.phase === "open" &&
        event.target === preview.anchor &&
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
