import type { Dataset, Workspace } from "../types.ts";
import { $, closest } from "../ui/dom.ts";
import { h } from "../ui/format.ts";
import { createSearchClient } from "./search/client.ts";
import type { SearchResult } from "./search/engine.ts";
import { createResultList } from "./results.ts";
import { highlightMatch } from "./search/highlight.ts";
import { SEARCH_PAGE_SIZE } from "./search/pages.ts";

interface TypeIndexOptions {
  onSelect: (type: string, field: string | undefined) => void;
}

export function createTypeIndex({ onSelect }: TypeIndexOptions) {
  const search = $<HTMLInputElement>("#search");
  const showAnonymous = $<HTMLInputElement>("#show-anonymous");
  const label = $("#result-label");
  const list = $("#types");
  const results = createResultList(
    list,
    (row) => row.dataset.type!,
    list,
    SEARCH_PAGE_SIZE,
  );
  let data: Dataset, state: Workspace;
  let searchClient: ReturnType<typeof createSearchClient>;
  let query: string | undefined;
  let anonymous = false;
  let present = new Set<string>();

  function row(r: SearchResult["record"], result?: SearchResult) {
    const name = result?.matches.find(
      (match) => !match.field && match.text === r.name,
    );
    const details =
      result?.matches
        .filter((match) => match !== name)
        .map(
          (match) =>
            `<small>${highlightMatch(match.text, match.indices)}</small>`,
        )
        .join("") ?? "";
    return `<button class="type-button ${r.kind} ${present.has(r.id) ? "active" : ""}" data-type="${h(r.id)}" ${result?.field ? `data-field="${h(result.field.id)}"` : ""} title="${h(r.name)}"><span class="type-kind ${r.kind}">${r.kind[0].toUpperCase()}</span><span class="type-button-text"><span class="type-button-name">${name ? highlightMatch(r.name, name.indices) : h(r.name)}</span>${details}</span></button>`;
  }

  const empty = '<div class="type-empty">No matching types</div>';
  function render(nextState = state) {
    state = nextState;
    const q = search.value.trim().toLowerCase();
    const showAnon = showAnonymous.checked;
    const nextPresent = new Set(state.nodes.map((n) => n.type));
    if (q === query && showAnon === anonymous) {
      for (const id of present)
        if (!nextPresent.has(id))
          results.elements.get(id)?.classList.remove("active");
      for (const id of nextPresent)
        if (!present.has(id)) results.elements.get(id)?.classList.add("active");
      present = nextPresent;
      return;
    }
    query = q;
    anonymous = showAnon;
    present = nextPresent;
    if (q) {
      label.textContent = "SEARCHING…";
      list.setAttribute("aria-busy", "true");
      results.set(0, () => "");
    } else {
      const records = showAnon
        ? data.records
        : data.records.filter((r) => !r.anonymous);
      label.textContent = "ALL TYPES";
      list.setAttribute("aria-busy", "false");
      results.set(records.length, (i) => row(records[i]), empty);
    }
    searchClient.search(q, showAnon);
  }

  search.addEventListener("focus", () => searchClient?.prepare());
  search.addEventListener("input", () => data && render());
  showAnonymous.addEventListener("change", () => data && render());
  list.addEventListener("click", (event) => {
    const button = closest(event, "[data-type]");
    if (button && state) onSelect(button.dataset.type!, button.dataset.field);
  });

  return {
    render,
    setDataset(dataset: Dataset) {
      searchClient?.dispose();
      data = dataset;
      query = undefined;
      $("#type-count").textContent = String(data.records.length);
      searchClient = createSearchClient(data.records, (filtered) => {
        if (!query) return;
        if (!filtered) {
          results.set(0, () => "");
          label.textContent = "SEARCH FAILED";
          list.setAttribute("aria-busy", "false");
          return;
        }
        label.textContent = `${filtered.length} RESULTS`;
        results.setPages(
          filtered.length,
          (start, _end, paint) =>
            filtered.read(start, (rows) =>
              paint(rows.map((result) => row(result.record, result)).join("")),
            ),
          empty,
        );
        list.setAttribute("aria-busy", "false");
      });
    },
  };
}
