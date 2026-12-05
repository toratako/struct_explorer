"""Readable text, keyboard navigation and reachable controls at narrow widths."""

from playwright.sync_api import expect

from tests.browser.support import browser_session, open_app, run_cli
from tests.browser.support.actions import (
    choose_theme,
    open_document_graph,
    open_index,
    open_inspector,
    open_menu,
    set_zoom,
)
from tests.browser.support.assertions import contrast_check


def run(url, chromium):
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        open_app(page, url)
        open_document_graph(page)
        for theme in ["workbench", "workbench-black", "dark"]:
            choose_theme(page, theme)
            contrast_check(
                page,
                ".field-name, .field-type, .type-name, .field-offset, .type-button-name, .description, .memory-item",
            )
            open_menu(page)
            page.locator("#show-reserved").check()
            page.locator("#workspace-menu summary").click()
            contrast_check(page, ".reserved .field-name, .reserved .field-type")
            page.locator(".node-footer [data-source-file]").first.click()
            expect(page.locator(".source-code span").first).to_be_attached()
            contrast_check(page, ".source-code span, .line-number")
            page.keyboard.press("Escape")
            zoom = page.locator("#zoom-slider").input_value()
            set_zoom(page, 35)
            contrast_check(page, ".node-overview span")
            # Overview titles keep their screen size as the graph shrinks.
            titles = page.locator(".node-overview span")
            sizes = titles.evaluate_all(
                "els => els.map(el => parseFloat(getComputedStyle(el).fontSize) * .35)"
            )
            set_zoom(page, 20)
            smaller = titles.evaluate_all(
                "els => els.map(el => parseFloat(getComputedStyle(el).fontSize) * .20)"
            )
            assert all(abs(a - b) < 0.1 for a, b in zip(sizes, smaller))
            set_zoom(page, zoom)
            page.locator(".edge").first.focus()
            page.keyboard.press("Enter")
            expect(page.locator("#edge-navigation")).to_be_visible()
            contrast_check(page, "#edge-navigation span, #edge-navigation small")
            page.keyboard.press("Escape")

        # Roving tabs and field expansion must leave keyboard focus usable.
        page.locator("#tab-detail").focus()
        page.keyboard.press("ArrowRight")
        expect(page.locator("#tab-references")).to_be_focused()
        expect(page.locator("#tab-references")).to_have_attribute(
            "aria-selected", "true"
        )
        expect(page.locator("#inspector-content")).to_have_attribute(
            "aria-labelledby", "tab-references"
        )
        page.keyboard.press("Home")
        expect(page.locator("#tab-detail")).to_be_focused()
        page.keyboard.press("Tab")
        expect(page.locator("#inspector-content")).to_be_focused()
        row = page.locator(".field-row").filter(
            has=page.get_by_text("storage_fields", exact=True)
        )
        row.focus()
        page.keyboard.press("Enter")
        expect(
            page.locator(".node-select").filter(has_text="storage_t")
        ).to_be_focused()
        page.locator("#canvas").focus()
        before = page.locator("#world").get_attribute("style")
        page.keyboard.press("ArrowLeft")
        assert page.locator("#world").get_attribute("style") != before
        page.keyboard.press("/")
        expect(page.locator("#search")).to_be_focused()

        for theme in ["workbench", "workbench-black", "dark"]:
            choose_theme(page, theme)
            page.set_viewport_size({"width": 320, "height": 568})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            open_index(page)
            expect(page.locator("#search")).to_be_in_viewport()
            open_inspector(page)
            expect(page.locator("#close-inspector")).to_be_in_viewport()
            page.locator("#close-inspector").click()
            open_menu(page)
            expect(page.locator("#theme")).to_be_in_viewport()
            page.locator("#workspace-menu summary").click()
            for selector in [
                "#toggle-index",
                "#toggle-inspector",
                "#remove-branch",
                "#referenced-by",
                "#expand-all",
                "#arrange",
                "#fit",
                "#zoom-slider",
                "#focus-back",
                "#focus-forward",
            ]:
                control = page.locator(selector)
                expect(control).to_be_in_viewport()
                bounds = control.bounding_box()
                assert bounds["width"] >= 24 and bounds["height"] >= 24
            page.locator(".edge").first.focus()
            page.keyboard.press("Enter")
            popup = page.locator("#edge-navigation").bounding_box()
            assert popup["x"] >= 0 and popup["x"] + popup["width"] <= 320
            assert popup["y"] >= 0 and popup["y"] + popup["height"] <= 568
            page.keyboard.press("Escape")
            # Added commands must also fit between the compact breakpoints.
            for width in [390, 601, 801]:
                page.set_viewport_size({"width": width, "height": 568})
                for control in page.locator(
                    ".topbar > button, .topbar > select, .workspace-menu > summary"
                ).all():
                    expect(control).to_be_in_viewport(ratio=1)
                    assert control.bounding_box()["width"] >= 24
            page.set_viewport_size({"width": 1440, "height": 1000})
    print(
        "Accessibility checks passed: text contrast in all themes, keyboard navigation and reachable 320px controls."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
