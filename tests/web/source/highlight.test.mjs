import test from "node:test";
import assert from "node:assert/strict";
import { highlightLines } from "../../../src/source/highlight.ts";

test("C tokens preserve multiline context and distinguish code from comments", async () => {
  const lines = [
    "/* comment",
    "int still_comment = 42;",
    "*/",
    "int main(void) { return 42; }",
    'const char *s = "text";',
  ];
  const { tokens } = await highlightLines(lines);
  const keyword = tokens[3].find((token) => token.content === "int");
  for (const property of ["color", "--shiki-light"]) {
    const comment = tokens[0][0].htmlStyle[property];
    assert.ok(
      tokens[1].every((token) => token.htmlStyle[property] === comment),
    );
    assert.notEqual(comment, keyword.htmlStyle[property]);
  }
  // A cached highlighter must not carry comment state into the next file.
  await highlightLines(["/* unclosed"]);
  assert.equal(
    (await highlightLines(["int next;"])).tokens[0][0].htmlStyle.color,
    keyword.htmlStyle.color,
  );
});

test("tokenization preserves whitespace, blank lines, Unicode and literal markup", async () => {
  const lines = [
    "",
    "\tint value = 1;  ",
    'const char *s = "<script>alert(1)</script> & Unicode ✓";',
    "#define VALUE \\",
    "  42",
    "",
    "",
  ];
  const { tokens } = await highlightLines(lines);
  assert.deepEqual(
    tokens.map((line) => line.map((token) => token.content).join("")),
    lines,
  );
  assert.deepEqual((await highlightLines([""])).tokens, [[]]);
});

test("continuing a highlight batch preserves both themes across multiline C constructs", async () => {
  for (const lines of [
    ["/* comment", "int in_comment;", "*/ int code;"],
    ["#define SUM(a) \\", "  ((a) + 1)", "int next;"],
  ]) {
    const first = await highlightLines(lines.slice(0, 1));
    const rest = await highlightLines(lines.slice(1), first.grammarState);
    const full = await highlightLines(lines);
    const colors = (rows) =>
      rows.map((row) =>
        row.map(({ content, htmlStyle }) => [content, htmlStyle]),
      );
    assert.deepEqual(
      colors([...first.tokens, ...rest.tokens]),
      colors(full.tokens),
    );
  }
});
