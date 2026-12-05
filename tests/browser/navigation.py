"""Exercise focus history, quick zoom, edge navigation and overview rendering."""

import json
import re

from playwright.sync_api import expect

from tests.browser.support import browser_session, dataset, open_app, run_cli
from tests.browser.support.actions import (
    edge_point,
    open_edge,
    open_type,
    select_dataset,
    set_zoom,
    wait_for_navigation,
)
from tests.browser.support.geometry import assert_in_view, positions


def run(url, chromium):
    data = dataset("fixture-v2")
    records = {r["name"]: r for r in data["records"]}
    root, child, sibling = [
        records[n] for n in ("document_t", "management_t", "history_t")
    ]
    first, second = [
        next(f for f in root["fields"] if f["name"] == n)
        for n in ("management_fields", "history_fields")
    ]
    fixture = {
        "schemaVersion": 1,
        "dataset": data["meta"]["id"],
        "commit": data["meta"]["commit"],
        "nodes": [
            {"type": r["id"], "x": x, "y": y}
            for r, x, y in [(root, 40, 30), (child, 660, 30), (sibling, 660, 500)]
        ],
        "zOrder": [r["id"] for r in (root, child, sibling)],
        "edges": [
            {"from": root["id"], "field": f["id"], "to": f["target"]}
            for f in (first, second)
        ],
        "selection": {"type": root["id"], "field": first["id"]},
        "view": {"x": 0, "y": 0, "zoom": 0.8},
        "expanded": [],
        "showReserved": False,
        "autoArrange": False,
        "layoutMethod": "standard",
    }
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        expect(page.locator("#dataset")).to_be_enabled()
        page.locator("#close-index").click()
        page.locator("#close-inspector").click()

        def load():
            page.locator("#import-file").set_input_files(
                {
                    "name": "navigation.json",
                    "mimeType": "application/json",
                    "buffer": json.dumps(fixture).encode(),
                }
            )
            expect(page.locator("#focus-back")).to_be_disabled()
            expect(page.locator("#focus-forward")).to_be_disabled()
            expect(page.locator(".edge")).to_have_count(2)
            expect(page.locator("#zoom-slider")).to_have_value("80")

        load()
        source = page.locator(f'[data-node="{root["id"]}"]')
        target = page.locator(f'[data-node="{child["id"]}"]')
        active = page.locator(f'.edge[data-field="{first["id"]}"]')
        hovered = page.locator(f'.edge[data-field="{second["id"]}"]')
        # Hover has its own visible halo; the previous selection stays traced.
        source.locator(f'[data-field="{second["id"]}"]').hover()
        expect(active).to_have_class(re.compile(r"\bactive\b"))
        expect(hovered).to_have_class(re.compile(r"\bhovered\b"))
        expect(hovered).not_to_have_class(re.compile(r"\bactive\b"))
        assert hovered.locator(".edge-hover").evaluate(
            "el => getComputedStyle(el).stroke !== 'none'"
        )
        expect(page.locator(f'[data-node="{sibling["id"]}"]')).to_have_class(
            re.compile("hovered-target")
        )
        page.mouse.move(10, 10)
        expect(page.locator(".edge.hovered")).to_have_count(0)
        expect(active).to_have_class(re.compile(r"\bactive\b"))

        # Actual SVG hit testing opens both destinations without moving the camera.
        before = page.locator("#world").get_attribute("style")
        open_edge(page, active)
        expect(page.locator("#edge-source-name")).to_have_text(
            "document_t.management_fields"
        )
        assert page.locator("#world").get_attribute("style") == before
        page.locator("#edge-target").click()
        wait_for_navigation(page)
        expect(page.locator(".struct-node.selected")).to_have_attribute(
            "data-node", child["id"]
        )
        assert_in_view(page, target.locator(".node-header"))
        destination = page.locator("#world").get_attribute("style")
        page.keyboard.press("Alt+ArrowLeft")
        wait_for_navigation(page)
        assert page.locator("#world").get_attribute("style") == before
        expect(source.locator(".field-row.active")).to_have_attribute(
            "data-field", first["id"]
        )
        page.locator("#focus-forward").click()
        wait_for_navigation(page)
        assert page.locator("#world").get_attribute("style") == destination
        # Keyboard opens the same chooser; source navigation focuses the field.
        active.focus()
        page.keyboard.press("Enter")
        expect(page.locator("#edge-source")).to_be_focused()
        page.keyboard.press("Escape")
        expect(active).to_be_focused()
        page.keyboard.press("Space")
        page.keyboard.press("Enter")
        wait_for_navigation(page)
        expect(source.locator(".field-row.active")).to_be_focused()
        assert_in_view(page, source.locator(".field-row.active"))

        # An edge drag pans without opening the chooser or moving cards.
        load()
        original = positions(page)
        point = edge_point(active)
        page.mouse.move(point["x"], point["y"])
        page.mouse.down()
        page.mouse.move(point["x"] + 70, point["y"] + 30, steps=5)
        page.mouse.up()
        expect(page.locator("#edge-navigation")).to_be_hidden()
        assert positions(page) == original
        assert page.locator("#world").get_attribute("style") != before
        expect(page.locator("#focus-back")).to_be_disabled()

        # Overview changes content and hit targets, never card/port geometry.
        load()
        routes = page.locator(".edge .edge-line").evaluate_all(
            "els => els.map(el => el.getAttribute('d'))"
        )
        set_zoom(page, 35)
        expect(source.locator(".node-overview")).to_be_visible()
        expect(source.locator(".node-fields")).to_be_hidden()
        # Covered fields cannot take focus, including through a programmatic jump.
        source.locator(".node-overview").focus()
        source.locator(".field-row").first.evaluate("el => el.focus()")
        expect(source.locator(".node-overview")).to_be_focused()
        assert source.locator(".node-overview").evaluate(
            "el => parseFloat(getComputedStyle(el).fontSize) * .35 >= 12"
        )
        assert positions(page) == original
        assert (
            page.locator(".edge .edge-line").evaluate_all(
                "els => els.map(el => el.getAttribute('d'))"
            )
            == routes
        )
        # Hysteresis keeps the title view around the boundary.
        set_zoom(page, 50)
        expect(source.locator(".node-overview")).to_be_visible()
        set_zoom(page, 60)
        expect(source.locator(".node-fields")).to_be_visible()
        set_zoom(page, 50)
        expect(source.locator(".node-fields")).to_be_visible()
        set_zoom(page, 35)
        source.locator(".node-overview").dblclick()
        wait_for_navigation(page)
        expect(page.locator("#zoom-slider")).to_have_value("100")
        expect(source.locator(".node-fields")).to_be_visible()
        source.locator(".node-title").dblclick()
        wait_for_navigation(page)
        for card in (source, target, page.locator(f'[data-node="{sibling["id"]}"]')):
            assert_in_view(page, card)
        assert positions(page) == original
        # Keyboard has the same quick-zoom toggle.
        page.locator("#canvas").focus()
        page.keyboard.press("z")
        wait_for_navigation(page)
        expect(page.locator("#zoom-slider")).to_have_value("100")

        # A new visit after Back discards Forward; removing a visited type skips it.
        load()
        open_type(page, "management_t")
        open_type(page, "history_t")
        page.locator("#canvas").focus()
        page.keyboard.press("Alt+ArrowLeft")
        wait_for_navigation(page)
        expect(page.locator("#focus-forward")).to_be_enabled()
        open_type(page, "storage_t")
        expect(page.locator("#focus-forward")).to_be_disabled()
        page.locator("#canvas").focus()
        page.keyboard.press("Delete")
        page.keyboard.press("Alt+ArrowLeft")
        wait_for_navigation(page)
        expect(page.locator(".struct-node.selected")).to_have_attribute(
            "data-node", child["id"]
        )

        # A jump renders intermediate positions; manual input cancels its old
        # destination, including after all scheduled frames would have run.
        page.clock.install()
        page.locator("#search").fill("history_t")
        before_motion = page.locator("#world").get_attribute("style")
        page.locator(f'#types [data-type="{sibling["id"]}"]').evaluate(
            "el => el.click()"
        )
        expect(page.locator("#canvas")).to_have_attribute("data-navigating", "true")
        page.clock.run_for(80)
        assert page.locator("#world").get_attribute("style") != before_motion
        page.locator("#canvas").focus()
        page.keyboard.press("ArrowRight")
        interrupted = page.locator("#world").get_attribute("style")
        expect(page.locator("#canvas")).not_to_have_attribute("data-navigating", "true")
        page.clock.run_for(500)
        assert page.locator("#world").get_attribute("style") == interrupted

        # Reduced motion reaches the destination in the activation task.
        page.emulate_media(reduced_motion="reduce")
        page.locator("#search").fill("history_t")
        page.locator(f'#types [data-type="{sibling["id"]}"]').evaluate(
            "el => el.click()"
        )
        expect(page.locator("#canvas")).not_to_have_attribute("data-navigating", "true")
        assert_in_view(
            page, page.locator(f'[data-node="{sibling["id"]}"] .node-header')
        )
        # A pending animation cannot overwrite the newly loaded dataset.
        page.emulate_media(reduced_motion="no-preference")
        page.locator("#search").fill("document_t")
        page.locator(f'#types [data-type="{root["id"]}"]').evaluate("el => el.click()")
        select_dataset(page, "fixture-v1")
        page.clock.run_for(500)
        expect(page.locator(".struct-node")).to_have_count(0)
        expect(page.locator("#canvas")).not_to_have_attribute("data-navigating", "true")
        expect(page.locator("#focus-back")).to_be_disabled()
        expect(page.locator("#focus-forward")).to_be_disabled()
        assert not errors, errors
    print(
        "Navigation checks passed: independent hover, SVG/keyboard jumps, history, drag, quick zoom, semantic rendering and reduced motion."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
