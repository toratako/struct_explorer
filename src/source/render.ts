import type { GrammarState, ThemedToken } from "shiki";

const blockSize = 32;

export interface Source {
  lines: string[];
  tokens: Map<number, ThemedToken[][]>;
  endStates: (GrammarState | undefined)[];
}

function paintRow(code: Element, tokens: ThemedToken[]) {
  const fragment = document.createDocumentFragment();
  for (const token of tokens) {
    const span = document.createElement("span");
    span.textContent = token.content;
    for (const [property, value] of Object.entries(token.htmlStyle ?? {}))
      span.style.setProperty(property, value);
    fragment.append(span);
  }
  code.replaceChildren(fragment);
}

function sourceRow(lines: string[], start: number) {
  const row = document.createElement("div");
  row.className = "source-line";
  const number = document.createElement("span");
  number.className = "line-number";
  number.setAttribute("aria-hidden", "true");
  number.textContent = lines.map((_, i) => start + i + 1).join("\n");
  const code = document.createElement("code");
  code.className = "source-code";
  code.textContent = lines.join("\n");
  row.append(number, code);
  return row;
}

export function renderSource(content: HTMLElement, source: Source) {
  const lines = document.createElement("div");
  lines.className = "source-lines";
  let target: Element | undefined;
  let disposed = false;
  let highlighting = false;
  const visible = new Set<HTMLElement>();
  const detailed = new Set<HTMLElement>();
  const colored = new WeakSet<HTMLElement>();

  // Keep the entire file searchable and selectable. Only the target and
  // colored blocks need separate row elements; cold blocks use multiline text.
  function expand(block: HTMLElement, start: number) {
    detailed.add(block);
    const count = Math.min(blockSize, source.lines.length - start);
    if (block.childElementCount === count) return;
    const rows = document.createDocumentFragment();
    for (let i = start; i < start + count; i++)
      rows.append(sourceRow([source.lines[i]], i));
    block.replaceChildren(rows);
  }

  const selection = document.getSelection();
  const selected = (block: Element) =>
    selection && !selection.isCollapsed && selection.containsNode(block, true);
  const nextBlock = () =>
    [...visible].find((block) => !colored.has(block) && !selected(block));

  function update() {
    for (const block of detailed) {
      if (
        visible.has(block) ||
        block === target?.parentElement ||
        selected(block)
      )
        continue;
      const start = Number(block.dataset.start);
      block.replaceChildren(
        sourceRow(source.lines.slice(start, start + blockSize), start),
      );
      detailed.delete(block);
      colored.delete(block);
    }
    if (!highlighting && nextBlock()) void highlightVisible();
  }

  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        const block = entry.target as HTMLElement;
        if (entry.isIntersecting) visible.add(block);
        else visible.delete(block);
      }
      update();
    },
    { root: content, rootMargin: "200px 0px" },
  );

  async function highlightVisible() {
    highlighting = true;
    try {
      const { highlightLines } = await import("./highlight.ts");
      let sliceStart = performance.now();
      while (!disposed) {
        const block = nextBlock();
        if (!block) break;
        const start = Number(block.dataset.start);
        let tokens = source.tokens.get(start);
        if (!tokens) {
          // Save grammar checkpoints for skipped lines. Only displayed blocks
          // need to retain their individual tokens.
          const index = Math.min(source.endStates.length, start / blockSize);
          const offset = index * blockSize;
          const result = await highlightLines(
            source.lines.slice(offset, offset + blockSize),
            source.endStates[index - 1],
          );
          if (disposed) return;
          if (index === source.endStates.length)
            source.endStates.push(result.grammarState);
          if (offset === start) {
            tokens = result.tokens;
            source.tokens.set(start, tokens);
          }
        }
        if (tokens && visible.has(block) && !selected(block)) {
          expand(block, start);
          for (let i = 0; i < block.children.length; i++)
            paintRow(block.children[i].lastElementChild!, tokens[i]);
          colored.add(block);
        }
        if (visible.size && performance.now() - sliceStart >= 8) {
          await new Promise<void>((resolve) => setTimeout(resolve, 0));
          sliceStart = performance.now();
        }
      }
    } catch (error) {
      observer.disconnect();
      visible.clear();
      // Source remains readable if the optional highlighter cannot load.
      console.warn("Syntax highlighting unavailable", error);
    } finally {
      highlighting = false;
    }
  }

  for (let start = 0; start < source.lines.length; start += blockSize) {
    const block = document.createElement("div");
    block.dataset.start = String(start);
    block.append(
      sourceRow(source.lines.slice(start, start + blockSize), start),
    );
    lines.append(block);
    observer.observe(block);
  }
  content.replaceChildren(lines);
  document.addEventListener("selectionchange", update);

  return {
    select(line: number) {
      target?.classList.remove("target");
      const index = line - 1;
      const start = Math.floor(index / blockSize) * blockSize;
      const block = lines.children[start / blockSize] as
        HTMLElement | undefined;
      if (block) expand(block, start);
      target = block?.children[index % blockSize];
      target?.classList.add("target");
      target?.scrollIntoView({ block: "center" });
      update();
    },
    dispose() {
      disposed = true;
      observer.disconnect();
      document.removeEventListener("selectionchange", update);
    },
  };
}
