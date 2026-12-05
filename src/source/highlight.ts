import type { GrammarState } from "shiki";
import { createHighlighterCore } from "shiki/core";
import { createJavaScriptRegexEngine } from "shiki/engine/javascript";
import c from "shiki/langs/c.mjs";
import githubDark from "shiki/themes/github-dark-default.mjs";
import githubLight from "shiki/themes/github-light-high-contrast.mjs";

const highlighter = createHighlighterCore({
  langs: [c],
  themes: [githubDark, githubLight],
  engine: createJavaScriptRegexEngine(),
});

export async function highlightLines(
  lines: string[],
  grammarState?: GrammarState,
) {
  return (await highlighter).codeToTokens(lines.join("\n"), {
    lang: "c",
    themes: {
      dark: "github-dark-default",
      light: "github-light-high-contrast",
    },
    defaultColor: "dark",
    grammarState,
  });
}
