type LoadPage = (
  start: number,
  end: number,
  paint: (html: string) => void,
) => void;

// Reserve the whole scrollbar, paint the visible pages first, and let the
// browser index the remaining rows for find-in-page during idle time.
export function createResultList(
  list: HTMLElement,
  rowKey: (element: HTMLElement) => string,
  scrollRoot = list,
  pageSize = 96,
) {
  const elements = new Map<string, HTMLElement>();
  let pages: HTMLElement[] = [];
  let count = 0;
  let load: LoadPage;
  const loading = new Set<HTMLElement>();
  let waitingFocus:
    { from: Element; page: HTMLElement; backwards: boolean } | undefined;
  let next = 0;
  let idle: number | undefined;
  let visible = false;

  function fill(page: HTMLElement | undefined) {
    if (
      !page ||
      page.firstChild ||
      loading.has(page) ||
      page.parentNode !== list
    )
      return;
    loading.add(page);
    const start = Number(page.dataset.page) * pageSize;
    load(start, Math.min(count, start + pageSize), (html) => {
      loading.delete(page);
      if (page.parentNode !== list) return;
      page.innerHTML = html;
      for (const el of page.children) {
        const row = el as HTMLElement;
        elements.set(rowKey(row), row);
      }
      observer.unobserve(page);
      if (waitingFocus?.page === page) {
        if (document.activeElement === waitingFocus.from) {
          const buttons = page.querySelectorAll("button");
          buttons[waitingFocus.backwards ? buttons.length - 1 : 0]?.focus();
        }
        waitingFocus = undefined;
      }
    });
  }

  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries)
        if (entry.isIntersecting) fill(entry.target as HTMLElement);
    },
    { root: scrollRoot, rootMargin: "500px 0px" },
  );

  // Every frame that follows a fill updates the whole list's layout and
  // visibility. Fill a few milliseconds of pages before each one.
  function fillIdlePages(deadline?: IdleDeadline) {
    idle = undefined;
    if (!visible) return;
    const start = performance.now();
    do {
      while (next < pages.length && pages[next].firstChild) next++;
      if (next >= pages.length) return;
      fill(pages[next++]);
    } while (
      loading.size < 4 &&
      performance.now() - start < 12 &&
      deadline &&
      deadline.timeRemaining() > 2
    );
    schedule();
  }

  function schedule() {
    if (visible && idle === undefined && next < pages.length)
      idle =
        typeof requestIdleCallback === "function"
          ? requestIdleCallback(fillIdlePages)
          : window.setTimeout(fillIdlePages, 32);
  }

  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (visible) schedule();
  }).observe(scrollRoot);

  list.addEventListener("focusin", (event) => {
    const page = (event.target as Element).closest<HTMLElement>("[data-page]");
    if (page) {
      const index = Number(page.dataset.page);
      fill(pages[index - 1]);
      fill(pages[index + 1]);
    }
  });
  list.addEventListener("keydown", (event) => {
    if (event.key !== "Tab" || !(event.target instanceof HTMLButtonElement))
      return;
    const page = event.target.closest<HTMLElement>("[data-page]");
    if (!page) return;
    const nextPage =
      pages[Number(page.dataset.page) + (event.shiftKey ? -1 : 1)];
    if (!nextPage || nextPage.firstChild) return;
    const buttons = page.querySelectorAll("button");
    if (event.target !== buttons[event.shiftKey ? 0 : buttons.length - 1])
      return;
    event.preventDefault();
    waitingFocus = {
      from: event.target,
      page: nextPage,
      backwards: event.shiftKey,
    };
    fill(nextPage);
  });

  function setPages(length: number, loadPage: LoadPage, empty = "") {
    if (idle !== undefined) {
      if (typeof cancelIdleCallback === "function") cancelIdleCallback(idle);
      else clearTimeout(idle);
      idle = undefined;
    }
    observer.disconnect();
    count = length;
    load = loadPage;
    loading.clear();
    waitingFocus = undefined;
    next = 0;
    elements.clear();
    pages = Array.from({ length: Math.ceil(count / pageSize) }, (_, i) => {
      const page = document.createElement("div");
      page.className = "catalog-page";
      page.dataset.page = String(i);
      page.style.setProperty(
        "--rows",
        String(Math.min(pageSize, count - i * pageSize)),
      );
      return page;
    });
    list.replaceChildren(...pages);
    if (!count) {
      list.innerHTML = empty;
      return;
    }
    for (const page of pages) observer.observe(page);
    fill(pages[0]);
    fill(pages.at(-1)); // Entering the list with Shift+Tab reaches its last result.
    schedule();
  }
  return {
    elements,
    setPages,
    set(length: number, row: (index: number) => string, empty = "") {
      setPages(
        length,
        (start, end, paint) => {
          let html = "";
          for (let i = start; i < end; ++i) html += row(i);
          paint(html);
        },
        empty,
      );
    },
  };
}
