"""Validate extraction against C semantics, including anonymous members and aliases."""

import tempfile
import unittest
from pathlib import Path

from tools.indexer import declarations as indexer

SOURCE = r"""
typedef enum { READY = 3, DONE = 9 } state_t;
typedef struct Node Node;
typedef Node *NodePtr;
struct Node {
    char tag;
    /** Payload value. */
    int value;
    NodePtr next;
    union { int count; long raw; };
    unsigned flags : 3;
    unsigned rest : 5;
    state_t state;
};
typedef struct { Node items[2]; NodePtr indirect[3]; } Container;
struct Other { int value; };
struct NamedMembers {
    union { int code; float real; } payload;
    struct { int count; } detail;
};
typedef _Atomic(NodePtr) AtomicNodePtr;
struct AtomicFields {
    _Atomic(struct Node *) self;
    AtomicNodePtr aliases[2];
    _Atomic(Node) value;
    _Atomic(Node) *indirect;
    _Atomic(int) scalar;
};
int read_node(Node *n) { return n->value; }
int read_other(struct Other *o) { return o->value; }
void set_node(Node *n) { n->value = 4; }
int read_named(struct NamedMembers *n) { return n->payload.code + n->detail.count; }
#define VARIANTS union { struct { int value; } small; struct { long value; } large; }
struct MacroMembers { VARIANTS; };
long read_macro(struct MacroMembers *m) { return m->small.value + m->large.value; }
#define NESTED union { struct { struct { int value; } data; } small; struct { struct { long value; } data; } large; }
struct NestedMacroMembers { NESTED; };
long read_nested(struct NestedMacroMembers *m) { return m->small.data.value + m->large.data.value; }
#define OVERLAYS union { int left; }; union { long right; }
struct MacroAnonymousFields { OVERLAYS; };
long read_anonymous(struct MacroAnonymousFields *m) { return m->left + m->right; }
"""


class ExtractorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        path = self.root / "fixture.c"
        path.write_text(SOURCE)
        self.ex = indexer.Extractor(self.root)
        self.tu = self.ex.index.parse(
            str(path),
            args=[
                "-x",
                "c",
                "-std=c17",
                "--target=x86_64-pc-linux-gnu",
                "-fparse-all-comments",
            ],
        )
        self.assertFalse(
            [
                d
                for d in self.tu.diagnostics
                if d.severity >= indexer.cx.Diagnostic.Error
            ]
        )
        self.ex.collect(self.tu)
        self.records = self.ex.materialize()
        self.by_name = {r["name"]: r for r in self.records.values()}

    def test_layout_and_padding(self):
        node = self.by_name["Node"]
        fields = {f["name"]: f for f in node["fields"]}
        self.assertEqual(node["size"], 32)
        self.assertEqual(node["align"], 8)
        self.assertEqual(fields["value"]["offsetBits"], 32)
        self.assertEqual(fields["next"]["offsetBits"], 64)
        self.assertIn({"offsetBits": 8, "sizeBits": 24}, node["padding"])
        self.assertEqual(fields["flags"]["sizeBits"], 3)
        self.assertEqual(
            fields["rest"]["offsetBits"], fields["flags"]["offsetBits"] + 3
        )
        self.assertIn("Payload value.", fields["value"]["comment"])

    def test_alias_pointer_array_and_anonymous_union(self):
        node = self.by_name["Node"]
        fields = {f["name"]: f for f in node["fields"]}
        self.assertEqual(fields["next"]["target"], node["id"])
        self.assertEqual(fields["next"]["relation"], "pointer")
        anon = next(f for f in node["fields"] if f["anonymous"])
        union = self.records[anon["target"]]
        self.assertEqual(union["kind"], "union")
        self.assertEqual({f["offsetBits"] for f in union["fields"]}, {0})
        container = self.by_name["Container"]
        self.assertEqual(container["fields"][0]["target"], node["id"])
        self.assertEqual(container["fields"][0]["relation"], "array")
        self.assertEqual(container["fields"][1]["relation"], "pointer")
        enum = self.records[fields["state"]["target"]]
        self.assertEqual(enum["values"][1]["value"], 9)

    def test_named_members_of_unnamed_records_keep_names_and_references(self):
        fields = {f["name"]: f for f in self.by_name["NamedMembers"]["fields"]}
        self.assertEqual(set(fields), {"payload", "detail"})
        self.ex.references(self.tu)
        for name, kind, member in (
            ("payload", "union", "code"),
            ("detail", "struct", "count"),
        ):
            with self.subTest(name=name):
                field = fields[name]
                self.assertFalse(field["anonymous"])
                target = self.records[field["target"]]
                self.assertEqual(target["kind"], kind)
                self.assertIn(member, {f["name"] for f in target["fields"]})
                refs = list(self.ex.refs[field["id"]].values())
                self.assertEqual([r["function"] for r in refs], ["read_named"])

    def test_references_resolve_declarations_not_field_names(self):
        self.ex.references(self.tu)
        field = next(f for f in self.by_name["Node"]["fields"] if f["name"] == "value")
        refs = list(self.ex.refs[field["id"]].values())
        self.assertEqual({r["function"] for r in refs}, {"read_node", "set_node"})
        self.assertEqual(len(refs), 2)
        self.ex.references(self.tu)
        self.assertEqual(len(self.ex.refs[field["id"]]), 2)

    def test_atomic_wrappers_preserve_targets_and_pointer_array_relations(self):
        fields = {f["name"]: f for f in self.by_name["AtomicFields"]["fields"]}
        for name, relation in (
            ("self", "pointer"),
            ("aliases", "pointer"),
            ("value", "embedded"),
            ("indirect", "pointer"),
        ):
            with self.subTest(name=name):
                self.assertEqual(fields[name]["target"], self.by_name["Node"]["id"])
                self.assertEqual(fields[name]["relation"], relation)
        self.assertIsNone(fields["scalar"]["target"])
        self.assertEqual(fields["self"]["type"], "_Atomic(struct Node *)")
        self.assertEqual(fields["self"]["size"], 8)

    def test_macro_expanded_anonymous_siblings_keep_distinct_layouts_and_references(
        self,
    ):
        self.ex.references(self.tu)
        for name, function in (
            ("MacroMembers", "read_macro"),
            ("NestedMacroMembers", "read_nested"),
        ):
            union = self.records[self.by_name[name]["fields"][0]["target"]]
            targets = []
            field_ids = []
            for field, size in zip(union["fields"], (4, 8), strict=True):
                record = self.records[field["target"]]
                if name == "NestedMacroMembers":
                    record = self.records[record["fields"][0]["target"]]
                targets.append(record["id"])
                self.assertEqual(record["size"], size)
                value = record["fields"][0]
                field_ids.append(value["id"])
                self.assertEqual(
                    [r["function"] for r in self.ex.refs[value["id"]].values()],
                    [function],
                )
            self.assertEqual(len(set(targets)), 2)
            self.assertEqual(len(set(field_ids)), 2)

    def test_macro_expanded_implicit_fields_have_distinct_ids_and_targets(self):
        fields = self.by_name["MacroAnonymousFields"]["fields"]
        self.assertEqual(len(fields), 2)
        self.assertEqual(len({f["id"] for f in fields}), 2)
        self.assertEqual(len({f["target"] for f in fields}), 2)
        self.ex.references(self.tu)
        for field, member in zip(fields, ("left", "right"), strict=True):
            value = self.records[field["target"]]["fields"][0]
            self.assertEqual(value["name"], member)
            self.assertEqual(
                [r["function"] for r in self.ex.refs[value["id"]].values()],
                ["read_anonymous"],
            )


if __name__ == "__main__":
    unittest.main()
