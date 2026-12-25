import type { Dataset, DatasetEntry, GetJSON, Toast } from "../types.ts";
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
  let current:
    | {
        data: Dataset;
        entry: DatasetEntry;
        base: URL;
        sources: Map<string, Source>;
      }
    | undefined;
  let sourceToken = 0;

  const dialog = $<HTMLDialogElement>("#source-dialog");
  const content = $("#source-content");
  let displayed:
    { file: string; view: ReturnType<typeof renderSource> } | undefined;

  function clearView() {
    displayed?.view.dispose();
    displayed = undefined;
  }

  async function showSource(file: string, line: number) {
    const path = current?.data.sources[file];
    if (!current || !path) {
      toast("Source not included.", true);
      return;
    }
    const { data, entry, base, sources } = current;
    const token = ++sourceToken;
    const isCurrent = () => token === sourceToken && dialog.open;
    $("#source-title").textContent = `${file} · ${entry.label}`;
    const link = externalSourceLink(
      entry.sourceLink,
      data.meta.commit,
      file,
      line,
    );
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
      let source = sources.get(file);
      if (!source)
        source = {
          lines: await getJSON<string[]>(new URL(path, base).href),
          tokens: new Map(),
          endStates: [],
        };
      if (!isCurrent()) return;
      sources.set(file, source);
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
    setDataset(data: Dataset, entry: DatasetEntry) {
      sourceToken++;
      current = {
        data,
        entry,
        base: new URL(`data/${entry.path}`, document.baseURI),
        sources: new Map(),
      };
      clearView();
      content.replaceChildren();
    },
  };
}
