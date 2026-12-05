import test from "node:test";
import assert from "node:assert/strict";
import { createRelationsTab } from "../../../src/inspector/relations.ts";

test("container annotations stay field-specific, expose provenance and never rewrite declared types", () => {
  const bag = { id: "bag", name: "Bag", fields: [] };
  const item = { id: "item", name: "<Item>", fields: [] };
  const owner = {
    id: "owner",
    name: "Owner",
    fields: [
      { id: "first", name: "first", target: "bag", relation: "embedded" },
      { id: "second", name: "second", target: "bag", relation: "embedded" },
    ],
  };
  const records = new Map([bag, item, owner].map((r) => [r.id, r]));
  const data = {
    annotations: [
      {
        owner: "owner",
        field: "first",
        target: "item",
        evidence: [
          { file: "use.c", line: 12, endLine: 12, text: 'insert("<item>")' },
        ],
      },
    ],
  };
  const before = structuredClone(owner);
  const tab = createRelationsTab(data, records);
  assert.equal(tab.render(owner, owner.fields[1]).count, 0);
  const view = tab.render(owner, owner.fields[0]);
  assert.equal(view.count, 1);
  assert.match(view.html, /data-open-type="item"/);
  assert.match(view.html, /data-source-file="use.c" data-source-line="12"/);
  assert.match(view.html, /&lt;Item&gt;/);
  assert.ok(!view.html.includes("<item>"));
  assert.match(tab.render(item).html, /data-open-type="owner"/);
  assert.deepEqual(owner, before);
  assert.equal(createRelationsTab({}, records).render(item).count, 0);
});
