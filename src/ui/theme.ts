import { $ } from "./dom.ts";

export function initTheme() {
  const root = document.documentElement;
  const select = $<HTMLSelectElement>("#theme");
  const meta = $<HTMLMetaElement>('meta[name="theme-color"]');

  function apply() {
    root.dataset.theme = select.value;
    meta.content = getComputedStyle(root).getPropertyValue("--bg").trim();
  }

  // index.html restores the preference before the first paint.
  select.value = root.dataset.theme ?? "workbench";
  apply();
  select.addEventListener("change", () => {
    apply();
    try {
      localStorage.setItem("struct-explorer-theme", select.value);
    } catch {
      // The theme still works for this tab when storage is unavailable.
    }
  });
}
