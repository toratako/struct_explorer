import type { Dataset, Toast, Workspace } from "../types.ts";
import { validateState } from "./graph.ts";
import { $, errorMessage } from "../ui/dom.ts";

// Own browser file IO and reject imports read for a dataset that has been replaced.
export function createWorkspaceFiles({
  getDataset,
  getState,
  onImport,
  toast,
}: {
  getDataset: () => Dataset;
  getState: () => Workspace | undefined;
  onImport: (state: Workspace) => void;
  toast: Toast;
}) {
  $("#export").addEventListener("click", () => {
    const state = getState();
    if (!state) return;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(state, null, 2)], { type: "application/json" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = `${getDataset().meta.id}-workspace.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("#import").addEventListener(
    "click",
    () => getState() && $<HTMLInputElement>("#import-file").click(),
  );
  $<HTMLInputElement>("#import-file").addEventListener("change", async () => {
    const input = $<HTMLInputElement>("#import-file");
    const file = input.files?.[0];
    if (!file) return;
    const activeData = getDataset();
    try {
      if (file.size > 5_000_000)
        throw new Error("Workspace files must be 5 MB or smaller.");
      const imported = JSON.parse(await file.text());
      const data = getDataset();
      if (data !== activeData)
        throw new Error("Dataset version changed during import.");
      onImport(validateState(imported, data));
      toast("Workspace imported");
    } catch (error) {
      toast(errorMessage(error), true);
    }
    input.value = "";
  });
}
