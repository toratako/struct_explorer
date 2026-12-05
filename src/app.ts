import type {
  Dataset,
  DatasetEntry,
  GetJSON,
  RecordMap,
  Workspace,
  Manifest,
} from "./types.ts";
import {
  createState,
  addType,
  removeType,
  removeTypeWithChildren,
  clearTypes,
} from "./workspace/graph.ts";
import { createCanvas } from "./canvas/view.ts";
import { createInspector } from "./inspector/view.ts";
import { createRelationsTab } from "./inspector/relations.ts";
import { loadInspectorTabs } from "../plugins/index.ts";
import { createSourceViewer } from "./source/viewer.ts";
import { findField, recordsById } from "./catalog/lookup.ts";
import { createTypeIndex } from "./catalog/view.ts";
import { createReferencedBy } from "./catalog/referrers.ts";
import { createWorkspaceFiles } from "./workspace/files.ts";
import { createWorkspaceStorage } from "./workspace/storage.ts";
import { loadSnapshot } from "./workspace/dataset.ts";
import { createPanels } from "./ui/panels.ts";
import { initTheme } from "./ui/theme.ts";
import { h } from "./ui/format.ts";
import { $, closest, errorMessage } from "./ui/dom.ts";
import licenseUrl from "../LICENSE.txt?url&no-inline";

let data: Dataset,
  datasetEntry: DatasetEntry,
  records: RecordMap,
  state: Workspace,
  manifest: Manifest,
  toastTimer: number | undefined,
  datasetRequest: AbortController | undefined;

initTheme();

const storage = createWorkspaceStorage({
  getSnapshot: () => (state && data ? { data, state } : undefined),
  onStatus: (status) => {
    $("#save-status").textContent = status;
  },
});
const { save, flush: saveNow } = storage;

const canvas = createCanvas({
  save,
  onSelectionChange: () => {
    inspector.render({ data, records, state });
    referencedBy.render(state);
  },
  onTypesChange: () => {
    typeIndex.render(state);
    referencedBy.render(state);
  },
  onRemove: remove,
  onLayoutError: () => toast("Layout failed", true),
  onExpandError: () => toast("Could not expand types", true),
});
const inspector = createInspector({
  onInspectField: canvas.inspectField,
  onOpenType: (type) => addSelectedType(type, undefined),
  onOpenPath: canvas.openReferencePath,
  onOpenTarget(type) {
    canvas.navigate(() => {
      if (state.selection)
        canvas.expand(state.selection.type, state.selection.field, false, type);
      canvas.select(type);
    });
  },
  onHover: canvas.highlightField,
});
const sourceViewer = createSourceViewer({ getJSON, toast });
const typeIndex = createTypeIndex({ onSelect: addSelectedType });
const referencedBy = createReferencedBy({
  onSelect(type, field) {
    if (innerWidth <= 800) {
      setPanel("index", false, false);
      setPanel("inspector", false, false);
    }
    canvas.openReference(type, field);
  },
});

function toast(message: string, error = false) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", error);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.hidden = true;
  }, 4000);
}

async function getJSON<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`${url} (${response.status})`);
  if (
    !response.body ||
    !new URL(url, document.baseURI).pathname.endsWith(".json.gz")
  )
    return response.json();

  // The response may already be decoded when gzip is a Content-Encoding.
  const [body, probe] = response.body.tee();
  const reader = probe.getReader();
  const prefix = [];
  try {
    while (prefix.length < 2) {
      const { done, value } = await reader.read();
      if (done) break;
      prefix.push(...value.subarray(0, 2 - prefix.length));
    }
  } finally {
    void reader.cancel().catch(() => {});
  }
  const decoded =
    prefix[0] === 0x1f && prefix[1] === 0x8b
      ? body.pipeThrough(new DecompressionStream("gzip"))
      : body;
  return new Response(decoded).json();
}

async function loadDataset(id: string) {
  const entry = manifest.datasets.find((d) => d.id === id);
  if (!entry) throw new Error("Dataset not found.");
  const datasetUrl = new URL(`data/${entry.path}`, document.baseURI);
  datasetRequest?.abort();
  datasetRequest = new AbortController();
  const { signal } = datasetRequest;
  const read: GetJSON = <T>(url: string) => getJSON<T>(url, signal);
  const result = await Promise.all([
    loadSnapshot(entry, datasetUrl, read, signal),
    loadInspectorTabs(entry.plugins, datasetUrl, read),
  ]).catch((error: unknown) => {
    if (!signal.aborted) throw error;
  });
  if (!result || signal.aborted) return;
  const [loaded, extensions] = result;
  saveNow();
  data = loaded;
  datasetEntry = entry;
  canvas.resetArrangement();
  records = recordsById(data);
  typeIndex.setDataset(data);
  referencedBy.setDataset(records);
  const restoration = storage.restore(data, id);
  state = restoration.state;
  if (restoration.failed) toast("Could not restore saved workspace.", true);
  sourceViewer.setDataset(data, entry);
  $<HTMLSelectElement>("#dataset").value = id;
  $<HTMLSelectElement>("#dataset").disabled = false;
  $<HTMLInputElement>("#search").value = "";
  $<HTMLInputElement>("#show-reserved").checked = state.showReserved;
  inspector.setExtensions([
    createRelationsTab(data, records),
    ...extensions.tabs,
  ]);
  render();
  save();
  if (extensions.errors.length) toast(extensions.errors.join("\n"), true);
}

function remove(type: string, withChildren = false) {
  if (withChildren) removeTypeWithChildren(state, type);
  else removeType(state, type);
  render();
  save();
}

function render() {
  $<HTMLButtonElement>("#clear-canvas").disabled = state.nodes.length === 0;
  typeIndex.render(state);
  canvas.render(records, state);
  inspector.render({ data, records, state });
  referencedBy.render(state);
}

function showInfo(title: string, html: string) {
  $("#info-title").textContent = title;
  $("#info-content").innerHTML = html;
  $<HTMLDialogElement>("#info-dialog").showModal();
}

function help() {
  const shortcuts = [
    ["Search", "/"],
    ["Toggle details", "I"],
    ["Expand type", "Enter"],
    ["Fit all", "F"],
    ["Auto-arrange", "A"],
    ["Show at 100%", "0"],
    ["Quick zoom / Fit all", "Double-click header · Z"],
    ["Back / Forward", "Alt + Left / Right"],
    ["Navigate connection", "Click edge · Enter on focused edge"],
    ["Pan canvas", "Arrow keys"],
    ["Remove selected type", "Delete"],
    ["Close details", "Esc"],
    ["Pan canvas", "Drag background"],
    ["Move type", "Drag header"],
    ["Zoom", "Mouse wheel"],
    ["Expand field", "Click field"],
  ];
  const modifiers = [
    ["cache count", "All terms (AND)"],
    ["cache | queue", "Either term (OR)"],
    ["=state", "Exact match"],
    ["^cache", "Prefix"],
    ["count$", "Suffix"],
    ["'count", "Literal substring"],
    ["!reserved", "Exclude"],
    ["!^reserved", "Exclude prefix"],
    ["!count$", "Exclude suffix"],
    ['"struct shared"', "Quoted phrase"],
    ["a\\|b", "Literal pipe"],
  ];
  showInfo(
    "Keyboard and mouse",
    `<div class="help-columns"><section aria-label="Keyboard and mouse">${shortcuts
      .map(
        ([action, key]) =>
          `<div class="shortcut-row"><span>${h(action)}</span><kbd>${h(key)}</kbd></div>`,
      )
      .join(
        "",
      )}</section><section aria-labelledby="search-modifiers-title"><h3 id="search-modifiers-title">Search modifiers</h3><dl class="search-modifiers">${modifiers
      .map(
        ([query, meaning]) =>
          `<dt><code>${h(query)}</code></dt><dd>${h(meaning)}</dd>`,
      )
      .join("")}</dl></section></div>`,
  );
}

$<HTMLSelectElement>("#dataset").addEventListener("change", () =>
  loadDataset($<HTMLSelectElement>("#dataset").value).catch((error) => {
    $<HTMLSelectElement>("#dataset").value = datasetEntry.id;
    toast(errorMessage(error), true);
  }),
);
function addSelectedType(type: string, fieldId: string | undefined) {
  canvas.navigate(() => {
    if (state.nodes.length === 0) state.view = { x: 0, y: 0, zoom: 1 };
    const existing = state.nodes.some((n) => n.type === type);
    addType(state, type, {
      x: (50 - state.view.x) / state.view.zoom,
      y: (50 - state.view.y) / state.view.zoom,
    });
    const r = records.get(type)!,
      field = findField(r, fieldId);
    if (field) {
      if (field.reserved) {
        state.showReserved = true;
        $<HTMLInputElement>("#show-reserved").checked = true;
      }
      if (!state.expanded.includes(r.id)) state.expanded.push(r.id);
    }
    state.selection = { type: r.id, field: field?.id ?? null };
    render();
    if (!existing) canvas.placeAddedNode(r.id);
    if (innerWidth <= 800) setPanel("index", false, false);
    canvas.focusType(r.id, field?.id);
    $("#canvas").focus({ preventScroll: true });
    save();
  });
}

document.addEventListener("click", (event) => {
  const source = closest(event, "[data-source-file]");
  if (source)
    sourceViewer.show(
      source.dataset.sourceFile!,
      Number(source.dataset.sourceLine),
    );
  const close = closest(event, "[data-close]");
  if (close) $<HTMLDialogElement>(`#${close.dataset.close}`).close();
});
$<HTMLInputElement>("#show-reserved").addEventListener("change", () => {
  if (state) {
    state.showReserved = $<HTMLInputElement>("#show-reserved").checked;
    canvas.render(records, state);
    inspector.render({ data, records, state });
    save();
  }
});
$<HTMLButtonElement>("#clear-canvas").addEventListener("click", () => {
  if (!state?.nodes.length) return;
  clearTypes(state);
  canvas.resetArrangement();
  canvas.highlightField(null);
  render();
  $("#canvas").focus({ preventScroll: true });
  save();
});
$("#reset").addEventListener("click", () => {
  if (data) {
    canvas.resetArrangement();
    const { autoArrange, layoutMethod } = state;
    state = createState(data);
    state.autoArrange = autoArrange;
    state.layoutMethod = layoutMethod;
    $<HTMLInputElement>("#show-reserved").checked = false;
    render();
    save();
  }
});
$<HTMLDetailsElement>("#workspace-menu").addEventListener("click", (e) => {
  if (closest(e, "button"))
    $<HTMLDetailsElement>("#workspace-menu").open = false;
});
document.addEventListener("pointerdown", (e) => {
  if (!closest(e, "#workspace-menu"))
    $<HTMLDetailsElement>("#workspace-menu").open = false;
});
$("#help").addEventListener("click", help);
$("#about").addEventListener("click", () => {
  showInfo(
    "About",
    `<p><strong>Struct Explorer</strong></p><dl><dt>Source code</dt><dd><a href="https://github.com/toratako/struct_explorer" target="_blank" rel="noopener">https://github.com/toratako/struct_explorer</a></dd><dt>License</dt><dd><a href="${h(licenseUrl)}" target="_blank" rel="noopener">Unlicense</a></dd></dl><p><a href="licenses.txt" target="_blank" rel="noopener">Third-party licenses</a></p><p><a href="https://github.com/kieler/elkjs" target="_blank" rel="noopener">ELK source code</a> (EPL-2.0)</p>`,
  );
});
$("#data-info").addEventListener("click", () => {
  if (!data) return;
  const m = data.meta,
    coverage = m.referenceCoverage,
    analysis = m.analysisCoverage,
    skipped = analysis?.skipped ?? coverage.skipped;
  showInfo(
    "About Analysis",
    `<dl><dt>Version</dt><dd>${h(m.version)}</dd><dt>Commit</dt><dd>${h(m.commit)}</dd><dt>Compiler</dt><dd>${h(m.compiler)}</dd><dt>Target</dt><dd>${h(m.target)}</dd><dt>Types</dt><dd>${data.records.length}</dd><dt>Scope</dt><dd>${analysis?.mode === "compilation-database" ? "Build files" : "Profile files"}</dd>${analysis ? `<dt>Type analysis</dt><dd>${analysis.parsed} / ${analysis.total} units</dd>` : ""}<dt>References</dt><dd>${coverage.parsed} / ${coverage.total} units</dd></dl><div class="detail-label">FLAGS</div><pre>${h(m.compilerArgs.join("\n"))}</pre>${skipped.length ? `<div class="detail-label">Excluded from analysis</div><pre>${h(skipped.map((s) => s.errors.join("\n")).join("\n\n"))}</pre>` : ""}${m.compilationDatabase ? `<p><a href="data/${h(datasetEntry.path.slice(0, datasetEntry.path.lastIndexOf("/") + 1) + m.compilationDatabase)}" target="_blank" rel="noopener">Build commands</a></p>` : ""}${datasetEntry.license ? `<p style="margin-top:20px"><a href="data/${h(datasetEntry.license)}" target="_blank" rel="noopener">Source license</a></p>` : ""}`,
  );
});

createWorkspaceFiles({
  getDataset: () => data,
  getState: () => state,
  onImport(imported) {
    state = imported;
    canvas.resetArrangement();
    $<HTMLInputElement>("#show-reserved").checked = state.showReserved;
    render();
    save();
  },
  toast,
});

const dialogs = document.getElementsByTagName("dialog");
document.addEventListener("keydown", (event) => {
  for (const dialog of dialogs) if (dialog.open) return;
  if (referencedBy.isOpen()) {
    if (event.key === "Escape") {
      event.preventDefault();
      referencedBy.close(true);
    }
    return;
  }
  if (
    !closest(event, "input,textarea,select") &&
    canvas.handleHistoryKeydown(event)
  )
    return;
  if (event.key === "Escape") {
    const layoutMenu = $<HTMLDetailsElement>("#layout-menu");
    if (layoutMenu.open) {
      layoutMenu.open = false;
      $("#layout-menu summary").focus({ preventScroll: true });
      return;
    }
    setPanel("index", false, false);
    setPanel("inspector", false, false);
    $<HTMLDetailsElement>("#workspace-menu").open = false;
    $("#canvas").focus();
    return;
  }
  if (
    closest(event, "input,textarea,select") ||
    event.ctrlKey ||
    event.metaKey ||
    event.altKey
  )
    return;
  if (event.key === "/") {
    event.preventDefault();
    setPanel("index", true);
  } else if (event.key.toLowerCase() === "i") {
    setPanel("inspector", Boolean($("#inspector-panel").hidden));
  } else if (event.key === "?") help();
  else if (state && event.key === "Delete" && state.selection)
    remove(state.selection.type);
  else canvas.handleKeydown(event);
});
window.addEventListener("pagehide", saveNow);
const setPanel = createPanels(canvas.updateView, inspector.refresh);

async function init() {
  manifest = await getJSON<Manifest>("data/manifest.json");
  manifest.datasets.sort((a, b) =>
    a.label.localeCompare(b.label, "en", { sensitivity: "base" }),
  );
  const { name } = manifest.app ?? {};
  if (typeof name === "string" && name.trim()) document.title = name;
  $<HTMLSelectElement>("#dataset").innerHTML = manifest.datasets
    .map((d) => `<option value="${h(d.id)}">${h(d.label)}</option>`)
    .join("");
  const preferred = storage.preferredDataset();
  await loadDataset(
    manifest.datasets.find((d) => d.id === preferred)?.id ??
      manifest.datasets[0].id,
  );
}
init().catch((error) => {
  $("#nodes").innerHTML =
    `<p class="error-panel">Could not load data.\n${h(errorMessage(error))}\nOpen this page through an HTTP server.</p>`;
  toast("Failed to load data.", true);
});
