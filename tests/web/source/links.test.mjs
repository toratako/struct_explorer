import test from "node:test";
import assert from "node:assert/strict";
import { externalSourceLink } from "../../../src/source/links.ts";

test("source exclusions hide generated files without hiding neighboring source paths", () => {
  const config = {
    urlTemplate: "https://sources.example.org/{revision}/{path}#L{line}",
    exclude: ["out/generated/**", "include/generated.h"],
  };
  for (const file of [
    "out/generated/node.h",
    "out/generated/nested/node.h",
    "include/generated.h",
    "@build/node.h",
  ])
    assert.equal(externalSourceLink(config, "abc", file, 1), null, file);
  for (const file of [
    "out/generated-other/node.h",
    "src/out/generated/node.h",
    "include/generated.hpp",
    "include/node.h",
  ])
    assert.ok(externalSourceLink(config, "abc", file, 1), file);
  assert.ok(
    externalSourceLink(
      { ...config, exclude: [] },
      "abc",
      "include/generated.h",
      1,
    ),
  );
});

test("source templates support different hosts, public revisions and encoded paths", () => {
  assert.deepEqual(
    externalSourceLink(
      {
        urlTemplate:
          "https://code.example.org/project/-/blob/{revision}/{path}#L{line}",
        revision: "release/v1",
        label: "Browse code",
      },
      "local-commit",
      "include/node #1.h",
      25,
    ),
    {
      url: "https://code.example.org/project/-/blob/release%2Fv1/include/node%20%231.h#L25",
      label: "Browse code",
    },
  );
  assert.deepEqual(
    externalSourceLink(
      {
        urlTemplate:
          "https://sources.example.org/{revision}/{path}?line={line}",
      },
      "abc123",
      "src/node.c",
      7,
    ),
    {
      url: "https://sources.example.org/abc123/src/node.c?line=7",
      label: "Open source",
    },
  );
  assert.ok(
    externalSourceLink(
      { urlTemplate: "https://sources.example.org/main/{path}" },
      "unknown",
      "types.h",
      1,
    ),
  );
});

test("missing or invalid source links stay unavailable", () => {
  for (const config of [
    undefined,
    {},
    { urlTemplate: "javascript:alert('{path}')" },
    { urlTemplate: "file:///{path}" },
    { urlTemplate: "//sources.example.org/{path}" },
    { urlTemplate: "https://sources.example.org/no-placeholder" },
    { urlTemplate: "https://sources.example.org/{unknown}/{path}" },
  ])
    assert.equal(externalSourceLink(config, "abc", "types.h", 1), null);
  assert.equal(
    externalSourceLink(
      { urlTemplate: "https://sources.example.org/{revision}/{path}" },
      "unknown",
      "types.h",
      1,
    ),
    null,
  );
  assert.equal(
    externalSourceLink(
      { urlTemplate: "https://sources.example.org/{path}" },
      "abc",
      "types.h",
      0,
    ),
    null,
  );
});
