import test from "node:test";
import assert from "node:assert/strict";
import { createAbiTab } from "../../abi.ts";

const record = (file) => ({ location: { file } });

test("TDX field matching stays within the header's metadata scope", () => {
  const scopes = [
    ["td_control_structures.h", "td_scope_metadata"],
    ["tdx_tdvps.h", "vcpu_scope_metadata"],
    ["tdx_global_data.h", "global_metadata"],
  ];
  const tab = createAbiTab({
    fields: scopes.map(([, scope]) => ({
      scope,
      "Field Name": "VALUE",
      "Base FIELD_ID (Hex)": scope,
    })),
  });
  for (const [file, scope] of scopes) {
    const view = tab.render(record(file), { name: "value" });
    assert.equal(view.count, 1);
    assert.ok(view.html.includes(scope));
    for (const [, other] of scopes)
      if (other !== scope) assert.ok(!view.html.includes(other));
  }
  assert.equal(tab.render(record("unrelated.h"), { name: "VALUE" }).count, 0);
  assert.equal(tab.render(record(scopes[0][0]), { name: "OTHER" }).count, 0);
  assert.equal(tab.render(record(scopes[0][0]), undefined).count, 0);
});

test("ABI metadata and field content are escaped, including access keys", () => {
  const tab = createAbiTab({
    archive: '<img src=x onerror="alert(1)">',
    fields: [
      {
        scope: "td_scope_metadata",
        version: "1.5<script>",
        "Field Name": "<VALUE>",
        Class: "<class>",
        "Base FIELD_ID (Hex)": "<id>",
        Description: ["<first>", "second"],
        "Access <x> for a Debug TD": "<allowed>",
        "Access Mask": "MASK_MUST_NOT_RENDER",
      },
    ],
  });
  const { html } = tab.render(record("td_control_structures.h"), {
    name: "<value>",
  });
  for (const text of [
    "1.5&lt;script&gt;",
    "&lt;img",
    "&lt;VALUE&gt;",
    "&lt;class&gt;",
    "&lt;id&gt;",
    "&lt;first&gt;\nsecond",
    "&lt;allowed&gt;",
    "Access &lt;x&gt;",
  ])
    assert.ok(html.includes(text), text);
  assert.ok(!html.includes("MASK_MUST_NOT_RENDER"));
});

test("malformed ABI tables fail while loading instead of breaking field selection", () => {
  for (const table of [
    null,
    {},
    { fields: [null] },
    { fields: [{ scope: 1, "Field Name": "x" }] },
    { fields: [{ scope: "td_scope_metadata", "Field Name": 1 }] },
  ])
    assert.throws(() => createAbiTab(table), /Invalid TDX ABI table/);
});
