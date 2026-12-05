"""Check actual hit targets for overlapping cards, including during drag."""

import json

from playwright.sync_api import expect

from tests.browser.support import (
    artifacts_directory,
    browser_session,
    dataset,
    open_app,
    run_cli,
)
from tests.browser.support.actions import menu_action, open_menu, wait_saved


def overlap_workspace():
    data = dataset("fixture-v2")
    ids = {r["name"]: r["id"] for r in data["records"]}
    a, b, c = (
        ids[name]
        for name in [
            "document_t",
            "management_t",
            "storage_t",
        ]
    )
    workspace = {
        "schemaVersion": 1,
        "dataset": data["meta"]["id"],
        "commit": data["meta"]["commit"],
        "nodes": [
            {"type": a, "x": 20, "y": 20},
            {"type": b, "x": 130, "y": 90},
            {"type": c, "x": 250, "y": 150},
        ],
        "edges": [],
        "zOrder": [a, b, c],
        "selection": {"type": c, "field": None},
        "view": {"x": 0, "y": 0, "zoom": 1},
        "expanded": [],
        "showReserved": False,
        "autoArrange": False,
        "layoutMethod": "standard",
    }
    return workspace, [a, b, c]


def top_at(page, x, y):
    return page.evaluate(
        "([x,y]) => document.elementFromPoint(x,y)?.closest('[data-node]')?.dataset.node",
        [x, y],
    )


def run(url, chromium):
    workspace, ids = overlap_workspace()
    artifacts = artifacts_directory()
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        expect(page.locator("#dataset")).to_be_enabled()
        expect(page.locator(".struct-node")).to_have_count(0)
        page.locator("#import-file").set_input_files(
            {
                "name": "overlap.json",
                "mimeType": "application/json",
                "buffer": json.dumps(workspace).encode(),
            }
        )
        expect(page.locator(".struct-node")).to_have_count(3)
        canvas = page.locator("#canvas").bounding_box()
        a = page.locator(".struct-node").nth(0)
        b = page.locator(".struct-node").nth(1)
        c = page.locator(".struct-node").nth(2)
        # All three cards cover this point. Activating an exposed corner of A
        # should raise the entire card, not just its border or individual fields.
        point = (canvas["x"] + 290, canvas["y"] + 210)
        a_box = a.bounding_box()
        page.mouse.move(a_box["x"] + 22, a_box["y"] + 25)
        page.mouse.down()
        assert top_at(page, *point) == ids[0], (
            "Dragging the older card did not bring it to the front"
        )
        page.mouse.move(a_box["x"] + 42, a_box["y"] + 45, steps=3)
        assert top_at(page, *point) == ids[0]
        page.mouse.up()
        assert top_at(page, *point) == ids[0], (
            "Card sank behind another after pointerup"
        )

        # Click an exposed part of B, over a field rather than its header.
        b_box = b.bounding_box()
        exposed = None
        for field in b.locator(".field-row:not(.linked)").all():
            rect = field.bounding_box()
            candidate = (
                b_box["x"] + b_box["width"] - 10,
                rect["y"] + rect["height"] / 2,
            )
            if top_at(page, *candidate) == ids[1]:
                exposed = candidate
                break
        assert exposed is not None, "Fixture must expose a plain field on the rear card"
        page.mouse.click(*exposed)
        assert top_at(page, *point) == ids[1], (
            "Field interaction did not raise its card"
        )

        # Keyboard focus raises obscured cards as a whole.
        c.locator(".node-select").focus()
        assert top_at(page, *point) == ids[2]
        a.locator(".node-select").focus()
        assert top_at(page, *point) == ids[0]
        for dx in [280, 340, 400]:
            for dy in [210, 250, 300]:
                assert top_at(page, canvas["x"] + dx, canvas["y"] + dy) == ids[0], (
                    "A child of a rear card painted above the active card"
                )

        # Re-rendering and restoration must preserve the whole stack, not only the top card.
        open_menu(page)
        page.locator("#show-reserved").check()
        assert top_at(page, *point) == ids[0]
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(3)
        assert top_at(page, *point) == ids[0]
        with page.expect_download() as downloaded:
            menu_action(page, "#export")
        export_path = artifacts / "stacking-workspace.json"
        downloaded.value.save_as(export_path)
        saved = json.loads(export_path.read_text())
        assert saved["zOrder"] == [ids[1], ids[2], ids[0]]
        menu_action(page, "#reset")
        page.locator("#import-file").set_input_files(export_path)
        expect(page.locator(".struct-node")).to_have_count(3)
        assert top_at(page, *point) == ids[0]
        assert not errors, errors
    print(
        "Stacking checks passed: pointer/keyboard hit targets and stack persistence through reload/export/import."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
