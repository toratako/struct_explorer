"""Exercise real worker layouts, saved preferences, undo and stale-result protection."""

import json

from playwright.sync_api import expect

from tests.browser.support import (
    artifacts_directory,
    browser_session,
    open_app,
    run_cli,
)
from tests.browser.support.actions import (
    defer_next_layout,
    finish_deferred_layout,
    menu_action,
    open_type,
    select_dataset,
    wait_for_canvas_updates,
    wait_saved,
)
from tests.browser.support.fixtures import CATALOG_EDGES, CATALOG_NODES
from tests.browser.support.geometry import assert_separate, positions


def choose(page, method):
    page.locator("#layout-menu summary").click()
    page.locator(f'[name="layout-method"][value="{method}"]').check()


def settled(page):
    expect(page.locator("#canvas")).to_have_attribute(
        "aria-busy", "false", timeout=30000
    )


def run(url, chromium):
    errors = []
    measurements = {}
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        # Delay actual worker requests for deterministic cancellation tests.
        page.add_init_script("""(() => {
          const NativeWorker = window.Worker;
          window.layoutDelay = 0;
          window.failLayoutWorker = false;
          window.Worker = class extends NativeWorker {
            constructor(...args) {
              if (window.failLayoutWorker) throw new Error('Worker unavailable');
              super(...args);
            }
            postMessage(...args) {
              if (args[0].cmd === 'layout' && window.layoutDelay)
                setTimeout(() => super.postMessage(...args), window.layoutDelay);
              else super.postMessage(...args);
            }
          };
        })()""")
        open_app(page, url)
        wait_saved(page)
        expect(page.locator("#clear-canvas")).to_be_disabled()
        open_type(page, "catalog_t")
        page.locator("#expand-all").click()
        settled(page)
        expect(page.locator(".struct-node")).to_have_count(CATALOG_NODES)
        page.locator("#zoom-slider").evaluate(
            "el => {el.value='75';el.dispatchEvent(new Event('input'));}"
        )
        original = positions(page)
        original_view = page.locator("#world").get_attribute("style")
        measurements["standard"] = original
        for method in ["network-simplex", "coffman-graham", "longest-path"]:
            choose(page, method)
            settled(page)
            expect(page.locator(".edge")).to_have_count(CATALOG_EDGES)
            expect(page.locator(".toast.error:visible")).to_have_count(0)
            expect(page.locator("#zoom-slider")).to_have_value("75")
            result = positions(page)
            assert [n["id"] for n in result] == [n["id"] for n in original]
            assert_separate(result)
            measurements[method] = result
            expect(page.locator("#undo-layout")).to_be_visible()
            page.locator("#undo-layout").click()
            assert positions(page) == original
            assert page.locator("#world").get_attribute("style") == original_view
            expect(
                page.locator('[value="standard"][name="layout-method"]')
            ).to_be_checked()

        choose(page, "network-simplex")
        settled(page)
        saved_positions = positions(page)
        with page.expect_download() as downloaded:
            menu_action(page, "#export")
        path = artifacts_directory() / "layout-method-workspace.json"
        downloaded.value.save_as(path)
        assert json.loads(path.read_text())["layoutMethod"] == "network-simplex"
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(CATALOG_NODES)
        expect(
            page.locator('[value="network-simplex"][name="layout-method"]')
        ).to_be_checked()
        assert positions(page) == saved_positions
        page.locator("#auto-arrange").check()
        settled(page)
        open_type(page, "document_t")
        settled(page)
        expect(page.locator(".struct-node")).to_have_count(CATALOG_NODES + 1)
        assert_separate(positions(page))
        page.locator("#clear-canvas").click()
        choose(page, "coffman-graham")
        open_type(page, "catalog_t")
        page.locator("#expand-all").click()
        settled(page)
        expect(page.locator(".struct-node")).to_have_count(CATALOG_NODES)
        assert_separate(positions(page))
        page.locator("#auto-arrange").uncheck()

        # Only the final method may win when several requests arrive in succession.
        page.evaluate("layoutDelay = 300")
        choose(page, "network-simplex")
        choose(page, "coffman-graham")
        choose(page, "longest-path")
        settled(page)
        assert positions(page) == measurements["longest-path"]
        page.evaluate("layoutDelay = 700")
        page.locator("#arrange").click()
        slider = page.locator("#zoom-slider")
        before_zoom = slider.input_value()
        slider.focus()
        page.keyboard.press("ArrowRight")
        changed_zoom = slider.input_value()
        assert float(changed_zoom) > float(before_zoom)
        expect(page.locator("#canvas")).to_have_attribute("aria-busy", "true")
        settled(page)
        expect(slider).to_have_value(changed_zoom)

        # Completing a layout in the middle of a background pan must keep the drag origin in sync.
        choose(page, "network-simplex")
        canvas = page.locator("#canvas").bounding_box()
        x, y = canvas["x"] + 4, canvas["y"] + 100
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 20, y + 20, steps=2)
        settled(page)
        before = page.locator(".struct-node").first.bounding_box()
        page.mouse.move(x + 40, y + 40, steps=2)
        after = page.locator(".struct-node").first.bounding_box()
        page.mouse.up()
        assert abs(after["x"] - before["x"] - 20) < 0.01, (before, after)
        assert abs(after["y"] - before["y"] - 20) < 0.01, (before, after)

        # A drag cancels a pending arrangement instead of overwriting the user's position.
        page.locator("#arrange").click()
        header = page.locator(".node-header").first.bounding_box()
        page.mouse.move(header["x"] + 20, header["y"] + 20)
        page.mouse.down()
        page.mouse.move(header["x"] + 60, header["y"] + 60, steps=3)
        page.mouse.up()
        moved = positions(page)
        page.wait_for_timeout(800)
        assert positions(page) == moved
        settled(page)

        # Returning to the same filter geometry must not let an older layout
        # overwrite positions the user is keeping while they search.
        query = page.get_by_role("searchbox", name="Search fields in catalog_t")
        query.fill("branch_")
        wait_for_canvas_updates(page)
        before_filter = positions(page)
        before_filter_view = page.locator("#world").get_attribute("style")
        defer_next_layout(page)
        query.fill("branch_1")
        query.fill("branch_")
        finish_deferred_layout(page)
        assert positions(page) == before_filter
        assert page.locator("#world").get_attribute("style") == before_filter_view
        expect(query).to_be_focused()

        # Importing a workspace cancels work that still refers to the old state.
        page.locator("#arrange").click()
        expect(page.locator("#canvas")).to_have_attribute("aria-busy", "true")
        page.locator("#import-file").set_input_files(path)
        expect(page.locator("#toast")).to_have_text("Workspace imported")
        assert positions(page) == saved_positions
        page.wait_for_timeout(800)
        assert positions(page) == saved_positions
        settled(page)

        page.locator("#arrange").click()
        page.locator("#clear-canvas").click()
        page.wait_for_timeout(800)
        expect(page.locator(".struct-node, .edge")).to_have_count(0)
        settled(page)
        open_type(page, "catalog_t")
        page.locator("#arrange").click()
        select_dataset(page, "fixture-v1")
        restored = positions(page)
        page.wait_for_timeout(800)
        assert positions(page) == restored
        select_dataset(page, "fixture-v2")
        expect(page.locator(".struct-node")).to_have_count(1)

        # Worker startup failure keeps the graph intact; a subsequent attempt can retry.
        page.evaluate("layoutDelay = 0; failLayoutWorker = true")
        before_failure = positions(page)
        choose(page, "longest-path")
        settled(page)
        expect(page.locator("#toast")).to_have_text("Layout failed")
        assert positions(page) == before_failure
        page.evaluate("failLayoutWorker = false")
        choose(page, "coffman-graham")
        settled(page)
        expect(page.locator("#undo-layout")).to_be_visible()
        page.locator("#layout-menu summary").click()
        page.keyboard.press("Escape")
        expect(page.locator("#layout-menu summary")).to_be_focused()
        expect(page.locator("#type-panel")).to_be_visible()
        for width in [390, 320]:
            page.set_viewport_size({"width": width, "height": 844})
            page.keyboard.press("Escape")
            page.locator("#layout-menu summary").click()
            for radio in page.locator("#layout-options label").all():
                box = radio.bounding_box()
                assert box["x"] >= 0 and box["x"] + box["width"] <= width, box
            page.keyboard.press("Escape")
        assert not errors, errors
    print(
        "Layout methods passed: real ELK worker, three layout methods, overlap checks, undo/settings, auto/bulk layout, responsive controls, latest request wins, pan/drag/clear/version safety and retry."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
