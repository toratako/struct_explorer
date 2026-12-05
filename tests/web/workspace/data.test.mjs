import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { unpackViewerDataset } from "../../../src/workspace/dataset.ts";

function readJSON(url) {
  const bytes = readFileSync(url);
  return JSON.parse(url.pathname.endsWith(".gz") ? gunzipSync(bytes) : bytes);
}

const manifest = readJSON(
  new URL("../../../public/data/manifest.json", import.meta.url),
);
for (const entry of manifest.datasets) {
  test(`${entry.label} snapshot has consistent layouts, links, references and source files`, async () => {
    const profile = readJSON(
      new URL(
        `../../../tools/indexer/profiles/${entry.id}.json`,
        import.meta.url,
      ),
    );
    assert.equal(profile.id, entry.id);
    assert.equal(profile.label, entry.label);
    const index = new URL(
      `../../../public/data/${entry.path}`,
      import.meta.url,
    );
    const base = new URL("./", index);
    const data = readJSON(index);
    if (entry.viewerIndex) {
      const expanded = await unpackViewerDataset(
        readJSON(new URL(entry.viewerIndex, base)),
      );
      assert.deepEqual(expanded, data);
    }
    assert.equal(data.meta.id, entry.id);
    assert.equal(data.meta.label, entry.label);
    if (data.meta.compilationDatabase)
      assert.ok(existsSync(new URL(data.meta.compilationDatabase, base)));
    for (const path of Object.values(entry.plugins ?? {}))
      assert.ok(existsSync(new URL(path, base)), path);
    const records = new Map(data.records.map((r) => [r.id, r]));
    const fields = new Set();
    assert.equal(records.size, data.records.length);
    assert.equal(
      data.meta.referenceCoverage.parsed +
        data.meta.referenceCoverage.skipped.length,
      data.meta.referenceCoverage.total,
    );
    if (entry.license)
      assert.ok(
        existsSync(
          new URL(`../../../public/data/${entry.license}`, import.meta.url),
        ),
      );
    const lines = new Map(
      Object.entries(data.sources).map(([name, path]) => {
        assert.ok(existsSync(new URL(path, base)));
        return [name, readJSON(new URL(path, base))];
      }),
    );
    const checkLocation = (location, label) => {
      const source = lines.get(location.file);
      assert.ok(source, `${label}: missing source ${location.file}`);
      assert.ok(
        location.line >= 1 &&
          location.endLine >= location.line &&
          location.endLine <= source.length,
        `${label}: invalid source range ${location.file}:${location.line}-${location.endLine}`,
      );
    };
    for (const record of data.records) {
      checkLocation(record.location, record.name);
      for (const field of record.fields) {
        checkLocation(field.location, `${record.name}.${field.name}`);
        fields.add(field.id);
        if (field.target) assert.ok(records.has(field.target), field.target);
        if (
          field.offsetBits !== null &&
          field.sizeBits !== null &&
          record.size !== null
        ) {
          assert.ok(field.offsetBits >= 0);
          assert.ok(
            field.offsetBits + field.sizeBits <= record.size * 8,
            `${record.name}.${field.name}`,
          );
        }
      }
    }
    for (const [id, refs] of Object.entries(data.references)) {
      assert.ok(fields.has(id), id);
      for (const ref of refs)
        assert.equal(lines.get(ref.file)[ref.line - 1].trim(), ref.text);
    }
    for (const annotation of data.annotations ?? []) {
      assert.ok(
        records
          .get(annotation.owner)
          ?.fields.some((f) => f.id === annotation.field),
      );
      assert.ok(records.has(annotation.target));
      assert.ok(annotation.evidence.length);
      for (const evidence of annotation.evidence)
        assert.equal(
          lines
            .get(evidence.file)
            .slice(evidence.line - 1, evidence.endLine)
            .map((s) => s.trim())
            .join("\n"),
          evidence.text,
        );
    }
  });
}
