"""Peek at referenced types without changing the graph, selection or view."""

from playwright.sync_api import expect

from tests.browser.support import browser_session, open_app, run_cli
from tests.browser.support.actions import (
    choose_theme,
    leave_field_preview,
    open_menu,
    open_type,
    preview_field,
    select_dataset,
    wait_for_navigation,
    wait_saved,
)
from tests.browser.support.assertions import contrast_check


def run(url, chromium):
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        open_type(page, "document_t")
        root = page.locator(".struct-node").filter(
            has=page.get_by_role("button", name="document_t", exact=True)
        )

        def field(card, name):
            return card.locator(".field-row").filter(
                has=page.get_by_text(name, exact=True)
            )

        row = field(root, "management_fields")
        wait_saved(page)
        saved = page.evaluate("JSON.stringify(localStorage)")
        view = page.locator("#world").get_attribute("style")
        preview = preview_field(page, row)
        expect(preview.get_by_role("heading")).to_have_text("management_t")
        addresses = preview.get_by_role("row").filter(has_text="addresses")
        expect(addresses.locator("td")).to_have_text(["0x10"])
        expect(
            preview.get_by_role("rowheader").filter(has_text="reserved")
        ).to_have_count(0)
        expect(page.locator(".struct-node")).to_have_count(1)
        expect(page.locator(".edge")).to_have_count(0)
        assert page.locator("#world").get_attribute("style") == view
        assert page.evaluate("JSON.stringify(localStorage)") == saved
        leave_field_preview(page)

        # Switching hover targets must not leave the previous type in the preview.
        preview_field(page, field(root, "storage_fields"))
        expect(preview.get_by_role("heading")).to_have_text("storage_t")
        preview_field(page, row)
        expect(preview.get_by_role("heading")).to_have_text("management_t")

        # The same trigger still opens a new card and navigates to an existing one.
        row.locator(".field-expand").click()
        wait_for_navigation(page)
        expect(preview).to_be_hidden()
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator(".edge")).to_have_count(1)
        open_type(page, "document_t")
        expect(row.locator(".field-expand svg")).to_be_visible()
        preview_field(page, row)
        expect(preview.get_by_role("heading")).to_have_text("management_t")
        row.locator(".field-expand").click()
        wait_for_navigation(page)
        expect(page.locator(".struct-node")).to_have_count(2)

        # Keyboard focus previews without activation; Escape only dismisses the preview.
        open_type(page, "document_t")
        leave_field_preview(page)
        root.locator(".node-select").focus()
        page.keyboard.press("Tab")
        expect(row).to_be_focused()
        expect(preview).to_be_visible()
        expect(preview.get_by_role("heading")).to_have_text("management_t")
        page.keyboard.press("Escape")
        expect(preview).to_be_hidden()
        expect(row).to_be_focused()
        expect(page.locator("#type-panel")).to_be_visible()
        page.keyboard.press("Tab")
        expect(preview).to_be_visible()
        expect(preview.get_by_role("heading")).to_have_text("storage_t")
        page.locator("#canvas").focus()
        expect(preview).to_be_hidden()

        # Enums and unions expose their values and array members, respectively.
        open_type(page, "management_t")
        management = page.locator(".struct-node").filter(
            has=page.get_by_role("button", name="management_t", exact=True)
        )
        preview_field(page, field(management, "mode"))
        expect(preview.get_by_role("rowheader")).to_have_text(
            ["DELIVERY_LOCAL", "DELIVERY_REMOTE"]
        )
        preview_field(page, field(management, "document_id"))
        expect(preview.get_by_role("heading")).to_have_text("identifier_t")
        expect(preview.locator("tbody td")).to_have_text(["0x00", "0x00"])

        # Keep the trigger exposed and the preview readable on narrow screens.
        page.set_viewport_size({"width": 320, "height": 568})
        open_type(page, "document_t")
        for theme in ["workbench", "workbench-black", "dark"]:
            choose_theme(page, theme)
            preview_field(page, row)
            bounds = preview.bounding_box()
            trigger = row.locator(".field-expand").bounding_box()
            assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= 320
            assert bounds["y"] >= 0 and bounds["y"] + bounds["height"] <= 568
            assert (
                bounds["y"] >= trigger["y"] + trigger["height"]
                or bounds["y"] + bounds["height"] <= trigger["y"]
            )
            assert preview.evaluate("el => el.scrollWidth <= el.clientWidth")
            contrast_check(
                page,
                "#field-preview :is(h2, th, td, span, p)",
            )
            view = page.locator("#world").get_attribute("style")
            preview.hover()
            page.mouse.wheel(0, 500)
            page.wait_for_function(
                "document.querySelector('#field-preview').scrollTop > 0"
            )
            assert page.locator("#world").get_attribute("style") == view
            leave_field_preview(page)

        open_menu(page)
        page.locator("#show-reserved").check()
        page.locator("#workspace-menu summary").click()
        preview_field(page, row)
        expect(
            preview.get_by_role("rowheader").filter(has_text="reserved")
        ).to_have_count(1)

        # Dataset replacement and a pending hover must not leave stale overlays.
        select_dataset(page, "fixture-v1")
        expect(preview).to_be_hidden()
        expect(page.locator(".struct-node")).to_have_count(0)
        open_type(page, "document_t")
        page.clock.install()
        row.locator(".field-expand").hover()
        page.locator("#clear-canvas").click()
        page.clock.run_for(1000)
        expect(preview).to_be_hidden()
        expect(page.locator(".struct-node")).to_have_count(0)
        assert not errors, errors
    print(
        "Field previews passed: unchanged workspace, click navigation, keyboard, enum/union content, scrolling, themes and stale-hover dismissal."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
