import type {
  DatasetEntry,
  GetJSON,
  InspectorContext,
  Manifest,
  Workspace,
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

type Session = Readonly<InspectorContext & { entry: DatasetEntry }>;

let session: Session | undefined,
  toastTimer: number | undefined,
  datasetRequest: AbortController | undefined;

function loaded(): Session {
  if (!session) throw new Error("No dataset is loaded");
  return session;
}

initTheme();

const storage = createWorkspaceStorage({
  getSnapshot: () => session,
  onStatus: (status) => {
    $("#save-status").textContent = status;
  },
});
const { save, flush: saveNow } = storage;

const canvas = createCanvas({
  save,
  onSelectionChange: () => {
    const current = loaded();
    inspector.render(current);
    referencedBy.render(current.state);
  },
  onTypesChange: () => {
    const { state } = loaded();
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
      const { selection } = loaded().state;
      if (selection)
        canvas.expand(selection.type, selection.field, false, type);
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

async function loadDataset(entry: DatasetEntry) {
  const id = entry.id;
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
  const [data, extensions] = result;
  saveNow();
  canvas.resetArrangement();
  const records = recordsById(data);
  typeIndex.setDataset(data);
  referencedBy.setDataset(records);
  const restoration = storage.restore(data, id);
  const { state } = restoration;
  session = { entry, data, records, state };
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
  render(session);
  save();
  if (extensions.errors.length) toast(extensions.errors.join("\n"), true);
}

function remove(type: string, withChildren = false) {
  const current = loaded();
  if (withChildren) removeTypeWithChildren(current.state, type);
  else removeType(current.state, type);
  render(current);
  save();
}

function render(current: Session) {
  const { records, state } = current;
  $<HTMLButtonElement>("#clear-canvas").disabled = state.nodes.length === 0;
  typeIndex.render(state);
  canvas.render(records, state);
  inspector.render(current);
  referencedBy.render(state);
}

function replaceWorkspace(current: Session, state: Workspace) {
  session = { ...current, state };
  $<HTMLInputElement>("#show-reserved").checked = state.showReserved;
  render(session);
  save();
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

function addSelectedType(type: string, fieldId: string | undefined) {
  const current = loaded();
  const { records, state } = current;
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
    render(current);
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
  if (!session) return;
  const { records, state } = session;
  state.showReserved = $<HTMLInputElement>("#show-reserved").checked;
  canvas.render(records, state);
  inspector.render(session);
  save();
});
$<HTMLButtonElement>("#clear-canvas").addEventListener("click", () => {
  if (!session?.state.nodes.length) return;
  clearTypes(session.state);
  canvas.resetArrangement();
  canvas.highlightField(null);
  render(session);
  $("#canvas").focus({ preventScroll: true });
  save();
});
$("#reset").addEventListener("click", () => {
  if (!session) return;
  canvas.resetArrangement();
  const { autoArrange, layoutMethod } = session.state;
  replaceWorkspace(session, {
    ...createState(session.data),
    autoArrange,
    layoutMethod,
  });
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
  if (!session) return;
  const { data, entry } = session;
  const m = data.meta,
    coverage = m.referenceCoverage,
    analysis = m.analysisCoverage,
    skipped = analysis?.skipped ?? coverage.skipped;
  showInfo(
    "About Analysis",
    `<dl><dt>Version</dt><dd>${h(m.version)}</dd><dt>Commit</dt><dd>${h(m.commit)}</dd><dt>Compiler</dt><dd>${h(m.compiler)}</dd><dt>Target</dt><dd>${h(m.target)}</dd><dt>Types</dt><dd>${data.records.length}</dd><dt>Scope</dt><dd>${analysis?.mode === "compilation-database" ? "Build files" : "Profile files"}</dd>${analysis ? `<dt>Type analysis</dt><dd>${analysis.parsed} / ${analysis.total} units</dd>` : ""}<dt>References</dt><dd>${coverage.parsed} / ${coverage.total} units</dd></dl><div class="detail-label">FLAGS</div><pre>${h(m.compilerArgs.join("\n"))}</pre>${skipped.length ? `<div class="detail-label">Excluded from analysis</div><pre>${h(skipped.map((s) => s.errors.join("\n")).join("\n\n"))}</pre>` : ""}${m.compilationDatabase ? `<p><a href="data/${h(entry.path.slice(0, entry.path.lastIndexOf("/") + 1) + m.compilationDatabase)}" target="_blank" rel="noopener">Build commands</a></p>` : ""}${entry.license ? `<p style="margin-top:20px"><a href="data/${h(entry.license)}" target="_blank" rel="noopener">Source license</a></p>` : ""}`,
  );
});

createWorkspaceFiles({
  getSession: () => session,
  onImport(state) {
    canvas.resetArrangement();
    replaceWorkspace(loaded(), state);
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
  else if (event.key === "Delete" && session?.state.selection)
    remove(session.state.selection.type);
  else canvas.handleKeydown(event);
});
window.addEventListener("pagehide", saveNow);
const setPanel = createPanels(canvas.updateView, inspector.refresh);

async function init() {
  const { app, datasets } = await getJSON<Manifest>("data/manifest.json");
  datasets.sort((a, b) =>
    a.label.localeCompare(b.label, "en", { sensitivity: "base" }),
  );
  const { name } = app ?? {};
  if (typeof name === "string" && name.trim()) document.title = name;
  const select = $<HTMLSelectElement>("#dataset");
  select.innerHTML = datasets
    .map((d) => `<option value="${h(d.id)}">${h(d.label)}</option>`)
    .join("");
  select.addEventListener("change", () =>
    loadDataset(datasets[select.selectedIndex]).catch((error) => {
      select.value = loaded().entry.id;
      toast(errorMessage(error), true);
    }),
  );
  const preferred = storage.preferredDataset();
  await loadDataset(datasets.find((d) => d.id === preferred) ?? datasets[0]);
}
init().catch((error) => {
  $("#nodes").innerHTML =
    `<p class="error-panel">Could not load data.\n${h(errorMessage(error))}\nOpen this page through an HTTP server.</p>`;
  toast("Failed to load data.", true);
});
