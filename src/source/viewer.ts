import type {
  Dataset,
  DatasetEntry,
  GetJSON,
  SourceLink,
  Toast,
} from "../types.ts";
import { $, errorMessage } from "../ui/dom.ts";
import { externalSourceLink } from "./links.ts";
import { renderSource, type Source } from "./render.ts";

export function createSourceViewer({
  getJSON,
  toast,
}: {
  getJSON: GetJSON;
  toast: Toast;
}) {
  let data: Dataset,
    sourceToken = 0;
  let sourceLink: SourceLink | undefined;
  let datasetLabel: string;
  let sourceBase: URL;
  const sourceCache = new Map<string, Source>();

  const dialog = $<HTMLDialogElement>("#source-dialog");
  const content = $("#source-content");
  let displayed:
    { file: string; view: ReturnType<typeof renderSource> } | undefined;

  function clearView() {
    displayed?.view.dispose();
    displayed = undefined;
  }

  async function showSource(file: string, line: number) {
    if (!data.sources[file]) {
      toast("Source not included.", true);
      return;
    }
    const token = ++sourceToken;
    const isCurrent = () => token === sourceToken && dialog.open;
    $("#source-title").textContent = `${file} · ${datasetLabel}`;
    const link = externalSourceLink(sourceLink, data.meta.commit, file, line);
    const anchor = $<HTMLAnchorElement>("#source-external");
    anchor.hidden = !link;
    anchor.removeAttribute("href");
    if (link) {
      anchor.href = link.url;
      anchor.textContent = link.label;
    }
    if (!dialog.open) dialog.showModal();
    if (displayed?.file === file) {
      displayed.view.select(line);
      return;
    }
    clearView();
    content.textContent = "Loading";
    try {
      let source = sourceCache.get(file);
      if (!source)
        source = {
          lines: await getJSON<string[]>(
            new URL(data.sources[file], sourceBase).href,
          ),
          tokens: new Map(),
          endStates: [],
        };
      if (!isCurrent()) return;
      sourceCache.set(file, source);
      const view = renderSource(content, source);
      displayed = { file, view };
      view.select(line);
    } catch (error) {
      if (isCurrent())
        content.textContent = `Could not open source. ${errorMessage(error)}`;
    }
  }

  return {
    show: showSource,
    setDataset(dataset: Dataset, entry: DatasetEntry) {
      datasetLabel = entry.label;
      sourceToken++;
      data = dataset;
      sourceLink = entry.sourceLink;
      sourceBase = new URL(`data/${entry.path}`, document.baseURI);
      clearView();
      content.replaceChildren();
      sourceCache.clear();
    },
  };
}
