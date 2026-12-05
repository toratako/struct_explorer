"""Navigation centers readable destinations without disturbing graph placement."""

import json

from playwright.sync_api import expect

from tests.browser.support import (
    browser_session,
    dataset,
    open_app,
    run_cli,
)
from tests.browser.support.actions import open_index, open_type, wait_saved
from tests.browser.support.geometry import (
    assert_centered,
    assert_in_view,
    assert_separate,
    positions,
)


def run(url, chromium):
    data = dataset("fixture-v2")
    records = {r["name"]: r for r in data["records"]}
    root = records["document_t"]
    key = next(f for f in root["fields"] if f["name"] == "storage_fields")
    catalog = records["catalog_t"]
    errors = []
    with browser_session(chromium) as browser:
        # Leave no vertical room for the compact Workbench cards to stack below
        # the root; this scenario specifically exercises placement to the left.
        page = browser.new_page(viewport={"width": 1800, "height": 500})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        expect(page.locator("#dataset")).to_be_enabled()
        expect(page.locator(".struct-node")).to_have_count(0)

        # An empty canvas must not inherit an unusable zoom from the last graph.
        page.locator("#zoom-slider").focus()
        page.keyboard.press("Home")
        open_type(page, "document_t")
        expect(page.locator("#zoom-slider")).to_have_value("100")
        assert_centered(page, page.locator(".struct-node"))

        def load(nodes, zoom=0.8):
            fixture = {
                "schemaVersion": 1,
                "dataset": data["meta"]["id"],
                "commit": data["meta"]["commit"],
                "nodes": nodes,
                "zOrder": [node["type"] for node in nodes],
                "edges": [],
                "selection": {"type": root["id"], "field": None},
                "view": {"x": 0, "y": 0, "zoom": zoom},
                "expanded": [],
                "showReserved": False,
                "autoArrange": False,
                "layoutMethod": "standard",
            }
            page.locator("#import-file").set_input_files(
                {
                    "name": "opening.json",
                    "mimeType": "application/json",
                    "buffer": json.dumps(fixture).encode(),
                }
            )
            expect(page.locator("#zoom-slider")).to_have_value(str(round(zoom * 100)))
            expect(page.locator(".struct-node")).to_have_count(len(nodes))

        # Opening near an edge places the new card nearby and centers it.
        load([{"type": root["id"], "x": 1000, "y": 60}])
        original = positions(page)
        row = page.locator(f'.field-row[data-field="{key["id"]}"]')
        row.focus()
        page.keyboard.press("Enter")
        target = page.locator(f'[data-node="{key["target"]}"]')
        expect(target.locator(".node-select")).to_be_focused()
        expect(page.locator(".struct-node")).to_have_count(2)
        opened = positions(page)
        assert opened[0] == original[0]
        assert_centered(page, target)
        assert_in_view(page, target)
        assert_separate(opened)
        view = page.locator("#world").get_attribute("style")

        # Inspector and index reuse the same card and retain the current view.
        page.locator("[data-open-target]").click()
        assert positions(page) == opened
        assert page.locator("#world").get_attribute("style") == view
        target_name = next(
            r["name"] for r in data["records"] if r["id"] == key["target"]
        )
        page.locator("#search").fill(target_name)
        page.locator(f'#types [data-type="{key["target"]}"]').click()
        assert positions(page) == opened
        assert page.locator("#world").get_attribute("style") == view
        expect(page.locator("#zoom-slider")).to_have_value("80")

        # A real, tall neighbour must be avoided using its measured height.
        page.set_viewport_size({"width": 1440, "height": 900})
        load(
            [
                {"type": root["id"], "x": 50, "y": 80},
                {"type": catalog["id"], "x": 530, "y": -250},
            ],
            zoom=0.75,
        )
        original = positions(page)
        row.click()
        expect(page.locator(".struct-node")).to_have_count(3)
        assert positions(page)[:2] == original
        assert_separate(positions(page))
        assert_in_view(page, target)
        expect(page.locator("#zoom-slider")).to_have_value("75")
        assert_centered(page, target)

        # Search reveals the matched row, even near the end of an expanded type.
        load([{"type": root["id"], "x": 50, "y": 80}], zoom=0.65)
        page.locator("#search").fill("child_indx_3")
        page.locator("#types .type-button").first.click()
        match = page.locator(".field-row.active")
        expect(match.locator(".field-name")).to_have_text("child_index_3")
        expect(page.locator("#zoom-slider")).to_have_value("65")
        assert_in_view(page, match)
        assert_separate(positions(page))
        assert_centered(page, match)
        view = page.locator("#world").get_attribute("style")
        page.locator("#types .type-button").first.click()
        assert page.locator("#world").get_attribute("style") == view
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator("#zoom-slider")).to_have_value("65")
        assert_in_view(page, match)

        # Overview titles expose quick zoom before individual field interaction.
        load([{"type": root["id"], "x": 50, "y": 80}], zoom=0.2)
        original = positions(page)
        page.locator(".node-overview").dblclick()
        expect(page.locator("#zoom-slider")).to_have_value("100")
        row.click()
        expect(page.locator("#zoom-slider")).to_have_value("100")
        assert positions(page)[0] == original[0]
        assert_centered(page, target)
        assert target.evaluate(
            "el => el.getAnimations().some(a => a.playState === 'running')"
        )
        open_type(page, "document_t")
        assert target.evaluate("el => el.getAnimations().length === 0")
        focused = page.locator(f'[data-node="{root["id"]}"]')
        assert focused.evaluate(
            "el => el.getAnimations().some(a => a.playState === 'running')"
        )
        animation = focused.evaluate_handle("el => el.getAnimations()[0]")
        page.locator("#clear-canvas").click()
        assert animation.evaluate("a => a.playState === 'idle'")
        animation.dispose()

        # Reduced motion keeps navigation usable with a steady, finite emphasis.
        page.emulate_media(reduced_motion="reduce")
        open_type(page, "document_t")
        assert_centered(page, focused)
        assert focused.evaluate("""el => el.getAnimations().every(a => {
          const frames = a.effect.getKeyframes().map(
            ({offset, computedOffset, easing, composite, ...style}) => JSON.stringify(style)
          );
          return new Set(frames).size <= 1;
        })""")
        focused.evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")
        assert focused.evaluate("el => el.getAnimations().length === 0")

        # On narrow screens, long cards keep their heading visible and fit horizontally.
        page.set_viewport_size({"width": 390, "height": 844})
        expect(page.locator("#type-panel")).to_be_hidden()
        open_index(page)
        open_type(page, "catalog_t")
        expect(page.locator("#type-panel")).to_be_hidden()
        assert_in_view(
            page, page.locator(f'[data-node="{catalog["id"]}"] .node-header')
        )
        assert not errors, errors
    print(
        "Opening checks passed: centered navigation, placement/reuse, matching fields, overview recovery, finite emphasis, reduced motion and narrow screens."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
