"""Filter incoming references across unloaded pages while preserving grouping and focus."""

from playwright.sync_api import expect

from tests.browser.support import browser_session, open_app, run_cli
from tests.browser.support.actions import (
    choose_theme,
    open_type,
    select_dataset,
    wait_for_canvas_frame,
)
from tests.browser.support.assertions import contrast_check
from tests.browser.support.fixtures import fixture_directory


def run(url, chromium):
    output = fixture_directory(reference_owners=70)
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        # Visible pages still load normally. Keep the middle pages unpainted
        # so a DOM-only filter cannot accidentally pass after idle prefetch.
        page.add_init_script("window.requestIdleCallback = () => 0;")
        open_app(page, url, fixture_output=output)
        button = page.locator("#referenced-by")
        popup = page.locator("#type-references")
        search = popup.get_by_role("searchbox", name="Search references")
        status = popup.get_by_role("status")
        results = page.locator("#type-references-list")
        references = results.locator(".type-reference")

        # The threshold counts fields, even when all belong to a single type.
        open_type(page, "ten_references_t")
        button.click()
        expect(search).to_be_hidden()
        expect(references.first).to_be_focused()
        page.keyboard.press("Escape")
        open_type(page, "eleven_references_t")
        button.click()
        expect(search).to_be_focused()
        search.fill("=eleven_10")
        expect(references).to_have_count(1)
        expect(search).to_be_visible()
        page.keyboard.press("Escape")
        expect(button).to_be_focused()

        open_type(page, "reference_target_t")
        button.click()
        expect(search).to_be_focused()
        expect(search).to_have_value("")
        expect(status).to_have_text("140 / 140")
        primary = popup.get_by_role(
            "button", name="reference_owner_40_t.primary", exact=True
        )
        expect(primary).to_have_count(0)
        search.press_sequentially("=REFERENCE_OWNER_40_T")
        expect(search).to_be_focused()
        expect(primary).to_be_visible()
        expect(references).to_have_count(2)
        expect(status).to_have_text("2 / 140")
        expect(results.locator("h3 mark")).to_have_text("reference_owner_40_t")
        expect(page.locator("#referenced-by-count")).to_have_text("140")
        page.keyboard.press("Escape")
        button.click()
        expect(search).to_have_value("=REFERENCE_OWNER_40_T")
        expect(search).to_be_focused()

        # A typo still finds the best owner, with other fuzzy candidates present.
        search.fill("reference_owenr_40_t primray")
        expect(references.first).to_have_attribute(
            "aria-label", "reference_owner_40_t.primary"
        )
        expect(references.first.locator("mark").first).to_be_visible()
        expect(results.locator("h3 mark").first).to_be_visible()
        expect(references).not_to_have_count(1)
        search.fill("=reference_owner_40_t !backup 'referrers.h")
        expect(references).to_have_count(1)
        expect(primary).to_be_visible()
        expect(results.locator(".type-reference-location mark")).to_have_text(
            "referrers.h"
        )
        search.fill("=primary =backup")
        expect(references).to_have_count(0)

        search.fill("missing_reference")
        expect(references).to_have_count(0)
        expect(status).to_have_text("0 / 140")
        expect(search).to_be_focused()
        search.fill("primary")
        expect(status).to_have_text("70 / 140")
        search.fill("REFERRERS.H")
        expect(status).to_have_text("140 / 140")
        search.fill("")
        search_box = search.bounding_box()
        results.evaluate("el => { el.scrollTop = el.clientHeight; }")
        wait_for_canvas_frame(page)
        assert results.evaluate("el => el.scrollTop > 0")
        assert search.bounding_box() == search_box

        search.fill("=reference_owner_40_t")
        expect(primary).to_be_in_viewport()
        page.keyboard.press("Tab")
        expect(primary).to_be_focused()
        page.keyboard.press("Enter")
        expect(popup).to_be_hidden()
        expect(page.locator(".field-row.active .field-name")).to_have_text("primary")
        expect(page.locator(".field-row.active")).to_be_focused()
        expect(page.locator(".edge")).to_have_count(1)

        # Search controls stay readable and inside the narrow popover.
        open_type(page, "reference_target_t")
        for theme in ["workbench", "workbench-black", "dark"]:
            choose_theme(page, theme)
            button.click()
            expect(search).to_be_focused()
            search.fill("=reference_owner_40_t =primary 'referrers.h")
            expect(primary.locator("mark")).to_be_visible()
            contrast_check(
                page,
                "#type-references-search, #type-references-status, #type-references mark",
            )
            page.keyboard.press("Escape")
        page.set_viewport_size({"width": 320, "height": 568})
        button.click()
        expect(search).to_be_focused()
        box, input_box = popup.bounding_box(), search.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 320
        assert box["y"] >= 0 and box["y"] + box["height"] <= 568
        assert input_box["x"] >= box["x"]
        assert input_box["x"] + input_box["width"] <= box["x"] + box["width"]
        search.fill("reference_owner_40_t")
        select_dataset(page, "fixture-v1")
        expect(popup).to_be_hidden()
        open_type(page, "reference_target_t")
        button.click()
        expect(search).to_have_value("")
        expect(status).to_have_text("140 / 140")
        assert not errors, errors
    print(
        "Reference search passed: thresholds, unloaded pages, grouping, counts, focus, scrolling, themes and dataset reset."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
