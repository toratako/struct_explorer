"""Exercise zoom, inspector highlights, and arrangement through real controls."""

import json
import re

from playwright.sync_api import expect

from tests.browser.support import (
    browser_session,
    dataset,
    open_app,
    run_cli,
)
from tests.browser.support.actions import (
    menu_action,
    open_document_graph,
    open_type,
    select_dataset,
    wait_for_canvas_updates,
    wait_for_navigation,
    wait_saved,
)
from tests.browser.support.geometry import assert_separate, positions


def run(url, chromium):
    data = dataset("fixture-v2")
    records = {r["name"]: r for r in data["records"]}
    root = records["document_t"]
    field = next(f for f in root["fields"] if f["name"] == "management_fields")
    key = next(f for f in root["fields"] if f["name"] == "storage_fields")
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        open_app(page, url)
        open_document_graph(page)
        slider = page.get_by_role("slider", name="Zoom level")

        def center():
            return page.evaluate(
                """()=>{const r=document.querySelector('#canvas').getBoundingClientRect(),m=new DOMMatrix(getComputedStyle(document.querySelector('#world')).transform);return [(r.width/2-m.e)/m.a,(r.height/2-m.f)/m.a]}"""
            )

        before = center()
        slider.focus()
        page.keyboard.press("End")
        expect(slider).to_have_value("200")
        expect(page.locator("#zoom-value")).to_have_text("200%")
        assert all(abs(a - b) < 0.001 for a, b in zip(before, center()))
        page.keyboard.press("Home")
        expect(slider).to_have_value("15")
        page.keyboard.press("ArrowRight")
        expect(slider).to_have_value("16")
        page.locator("#zoom-reset").click()
        expect(slider).to_have_value("100")
        page.locator("#fit").click()
        wait_for_navigation(page)
        assert slider.input_value() == page.locator("#zoom-value").inner_text().rstrip(
            "%"
        )

        item = page.locator(f'.memory-item[data-inspect-field="{field["id"]}"]')
        item.hover()
        expect(page.locator(f'.field-row[data-field="{field["id"]}"]')).to_have_class(
            re.compile("highlighted")
        )
        expect(page.locator(f'.edge[data-field="{field["id"]}"]')).to_have_class(
            re.compile("hovered")
        )
        expect(page.locator("#selection-summary .selection-title")).to_have_text(
            "document_t"
        )
        page.locator("#selection-summary").hover()
        expect(page.locator(".field-row.highlighted")).to_have_count(0)
        wait_for_navigation(page)
        visible_view = page.locator("#world").get_attribute("style")
        page.locator(f'.memory-item[data-inspect-field="{key["id"]}"]').click()
        wait_for_navigation(page)
        assert page.locator("#world").get_attribute("style") == visible_view
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator(f'.field-row[data-field="{key["id"]}"]')).to_have_class(
            re.compile("active")
        )
        expect(
            page.locator(f'.memory-item[data-inspect-field="{key["id"]}"]')
        ).to_have_attribute("aria-pressed", "true")
        type_pane = page.get_by_role("region", name="Selected type")
        field_pane = page.get_by_role("region", name="Selected field")
        expect(type_pane.get_by_role("heading", name="document_t")).to_be_visible()
        expect(field_pane.get_by_role("heading", name=key["name"])).to_be_visible()
        expect(field_pane.locator(".canonical")).to_contain_text("storage")
        top, bottom = type_pane.bounding_box(), field_pane.bounding_box()
        assert top["y"] + top["height"] <= bottom["y"] + 0.5

        open_type(page, "catalog_t")
        expect(page.locator("#type-panel")).to_be_visible()
        expect(field_pane).to_be_hidden()
        tail = next(
            f for f in records["catalog_t"]["fields"] if f["name"] == "child_index_3"
        )
        expect(page.locator(f'.field-row[data-field="{tail["id"]}"]')).to_have_count(0)
        page.locator(f'.memory-item[data-inspect-field="{tail["id"]}"]').click()
        row = page.locator(f'.field-row[data-field="{tail["id"]}"]')
        expect(row).to_have_class(re.compile("active"))
        wait_for_navigation(page)
        r = row.bounding_box()
        canvas = page.locator("#canvas").bounding_box()
        assert (
            canvas["y"] <= r["y"]
            and r["y"] + r["height"] <= canvas["y"] + canvas["height"]
        )

        # Keep the lower 40% stable while tabs and reference groups change.
        top, bottom = type_pane.bounding_box(), field_pane.bounding_box()
        assert abs(bottom["height"] - 0.4 * (top["height"] + bottom["height"])) <= 1, (
            top,
            bottom,
        )
        page.locator("#tab-relations").click()
        page.locator("#field-tab-references").click()
        for group in page.locator("#field-content .ref-file summary").all():
            group.click()
        wait_for_canvas_updates(page)
        assert type_pane.bounding_box() == top
        assert field_pane.bounding_box() == bottom
        page.locator("#tab-detail").click()
        page.locator("#field-tab-detail").click()
        wait_for_canvas_updates(page)

        item = page.locator(f'.memory-item[data-inspect-field="{tail["id"]}"]')
        item.focus()
        scroll = page.locator("#inspector-content").evaluate("el => el.scrollTop")
        page.keyboard.press("Enter")
        expect(item).to_be_focused()
        assert (
            page.locator("#inspector-content").evaluate("el => el.scrollTop") == scroll
        )

        fixture = {
            "schemaVersion": 1,
            "dataset": data["meta"]["id"],
            "commit": data["meta"]["commit"],
            "nodes": [
                {"type": r, "x": 20 + i * 10, "y": 20 + i * 10}
                for i, r in enumerate([root["id"], field["target"], key["target"]])
            ],
            "edges": [
                {"from": root["id"], "field": f["id"], "to": f["target"]}
                for f in [field, key]
            ],
            "zOrder": [root["id"], field["target"], key["target"]],
            "selection": {"type": root["id"], "field": None},
            "view": {"x": 15, "y": 25, "zoom": 1},
            "expanded": [],
            "showReserved": False,
            "autoArrange": False,
            "layoutMethod": "standard",
        }
        page.locator("#import-file").set_input_files(
            {
                "name": "layout.json",
                "mimeType": "application/json",
                "buffer": json.dumps(fixture).encode(),
            }
        )
        expect(page.locator(".struct-node")).to_have_count(3)
        # The previous graph also has three nodes; wait for the imported graph.
        expect(page.locator(".struct-node").last).to_have_attribute(
            "data-node", key["target"]
        )
        original = positions(page)
        old_view = page.locator("#world").get_attribute("style")
        page.locator("#arrange").click()
        expect(page.locator("#undo-layout")).to_be_visible()
        arranged = positions(page)
        assert [n["id"] for n in arranged] == [n["id"] for n in original]
        assert_separate(arranged)
        assert (
            arranged[0]["x"] < arranged[1]["x"] and arranged[0]["x"] < arranged[2]["x"]
        )
        expect(page.locator(".edge")).to_have_count(2)
        page.locator("#undo-layout").click()
        assert positions(page) == original
        assert page.locator("#world").get_attribute("style") == old_view
        page.locator("#canvas").focus()
        page.keyboard.press("a")
        assert positions(page) == arranged
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(3)
        assert positions(page) == arranged
        expect(page.locator("#undo-layout")).to_be_hidden()

        # Replacing a workspace with the same node IDs still invalidates undo.
        page.locator("#arrange").click()
        expect(page.locator("#undo-layout")).to_be_visible()
        page.locator("#tab-references").click()
        page.locator("#import-file").set_input_files(
            {
                "name": "layout.json",
                "mimeType": "application/json",
                "buffer": json.dumps(fixture).encode(),
            }
        )
        expect(page.locator("#undo-layout")).to_be_hidden()
        assert positions(page) == original
        expect(page.locator("#tab-references")).to_have_attribute(
            "aria-selected", "true"
        )
        page.locator("#arrange").click()
        menu_action(page, "#reset")
        expect(page.locator(".struct-node")).to_have_count(0)
        expect(page.locator("#undo-layout")).to_be_hidden()
        expect(page.locator("#tab-references")).to_have_attribute(
            "aria-selected", "true"
        )
        page.locator("#tab-detail").click()
        open_document_graph(page)

        # Bulk deletion clears the graph and transient selection, preserving the view.
        page.locator(f'.memory-item[data-inspect-field="{field["id"]}"]').click()
        page.locator("#arrange").click()
        expect(page.locator("#undo-layout")).to_be_visible()
        wait_for_navigation(page)
        before_view = page.locator("#world").get_attribute("style")
        page.get_by_role("button", name="Clear all", exact=True).click()
        expect(page.locator(".struct-node, .edge")).to_have_count(0)
        expect(page.locator("#empty")).to_be_visible()
        expect(page.locator("#inspector-content")).to_be_empty()
        expect(page.locator("#arrange")).to_be_disabled()
        expect(page.locator("#undo-layout")).to_be_hidden()
        expect(page.locator("#canvas")).to_be_focused()
        expect(page.locator("#types .active")).to_have_count(0)
        assert page.locator("#world").get_attribute("style") == before_view
        wait_saved(page)
        page.reload()
        expect(page.locator("#empty")).to_be_visible()
        expect(page.locator(".struct-node, .edge")).to_have_count(0)
        expect(
            page.get_by_role("button", name="Clear all", exact=True)
        ).to_be_disabled()
        open_type(page, "document_t")
        expect(page.locator(".struct-node")).to_have_count(1)
        page.locator(f'.memory-item[data-inspect-field="{field["id"]}"]').click()
        expect(page.get_by_role("button", name="Clear all", exact=True)).to_be_enabled()

        # Dataset changes reset the tab; removing every card leaves a usable canvas.
        page.locator("#tab-references").click()
        select_dataset(page, "fixture-v1")
        expect(page.locator("#tab-detail")).to_have_attribute("aria-selected", "true")
        open_type(page, "document_t")
        while page.locator(".struct-node").count():
            page.locator("#canvas").focus()
            page.keyboard.press("Delete")
        expect(page.locator("#empty")).to_be_visible()
        expect(page.locator("#arrange")).to_be_disabled()
        expect(page.locator("#inspector-content")).to_be_empty()
        open_type(page, "document_t")
        expect(page.locator(".struct-node")).to_have_count(1)
        expect(page.locator("#arrange")).to_be_enabled()
        assert not errors, errors
    print(
        "Workspace checks passed: zoom anchor, field inspection, arrangement/undo, persistence and bulk deletion."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
