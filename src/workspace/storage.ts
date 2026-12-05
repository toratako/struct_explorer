import { createState, validateState } from "./graph.ts";
import type { Dataset, Workspace } from "../types.ts";

interface Snapshot {
  data: Dataset;
  state: Workspace;
}

interface StorageOptions {
  getSnapshot: () => Snapshot | undefined;
  onStatus: (status: string) => void;
  getStorage?: () => Storage;
}

const storageKey = (data: Dataset) =>
  `struct-explorer-v1:${data.meta.id}:${data.meta.commit}`;

// Storage access stays inside the error boundary: even reading localStorage can fail.
export function createWorkspaceStorage({
  getSnapshot,
  onStatus,
  getStorage = () => localStorage,
}: StorageOptions) {
  let saveTimer: ReturnType<typeof setTimeout> | undefined;

  function flush() {
    clearTimeout(saveTimer);
    saveTimer = undefined;
    const snapshot = getSnapshot();
    if (!snapshot) return;
    try {
      getStorage().setItem(
        storageKey(snapshot.data),
        JSON.stringify(snapshot.state),
      );
      onStatus("Saved");
    } catch {
      onStatus("Could not save");
    }
  }

  function save() {
    if (saveTimer === undefined) onStatus("Saving");
    clearTimeout(saveTimer);
    saveTimer = setTimeout(flush, 250);
  }

  function restore(data: Dataset, datasetId = data.meta.id) {
    let state = createState(data);
    let restored = false;
    let failed = false;
    try {
      const storage = getStorage();
      const saved = storage.getItem(storageKey(data));
      if (saved) {
        state = validateState(JSON.parse(saved), data);
        restored = true;
      }
      storage.setItem("struct-explorer-dataset", datasetId);
    } catch {
      // Keep a valid restored workspace even if remembering its dataset fails.
      failed = true;
    }
    return { state, restored, failed };
  }

  function preferredDataset() {
    try {
      return getStorage().getItem("struct-explorer-dataset");
    } catch {
      return null;
    }
  }

  return { save, flush, restore, preferredDataset };
}
