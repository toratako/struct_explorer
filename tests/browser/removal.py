"""Remove a selected branch, preserve shared cards and restore the remaining graph."""

import re

from playwright.sync_api import expect

from tests.browser.support import browser_session, dataset, open_app, run_cli
from tests.browser.support.actions import open_type, wait_saved


def run(url, chromium):
    records = {record["name"]: record for record in dataset("fixture-v2")["records"]}
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        remove = page.get_by_role("button", name="Remove with children", exact=True)
        expect(remove).to_be_disabled()
        open_type(page, "document_t")
        page.get_by_role("button", name="Expand all", exact=True).click()
        expect(page.locator(".struct-node")).to_have_count(6)
        open_type(page, "management_t")
        management = page.locator(f'[data-node="{records["management_t"]["id"]}"]')
        management.locator(".field-row").filter(
            has=page.get_by_text("fatal", exact=True)
        ).click()
        expect(page.get_by_role("region", name="Selected field")).to_be_visible()
        remove.focus()
        page.keyboard.press("Enter")

        # The Inspector, index, edges and saved graph must follow the same deletion.
        expect(page.locator(".struct-node")).to_have_count(4)
        for name in ["document_t", "storage_t", "history_t", "identifier_t"]:
            expect(
                page.locator(f'[data-node="{records[name]["id"]}"]')
            ).to_be_attached()
        for name in ["management_t", "delivery_mode_t"]:
            expect(page.locator(f'[data-node="{records[name]["id"]}"]')).to_have_count(
                0
            )
            expect(
                page.locator(f'#types [data-type="{records[name]["id"]}"].active')
            ).to_have_count(0)
        expect(page.locator(".edge")).to_have_count(3)
        expect(
            page.get_by_role("region", name="Selected type").get_by_role("heading")
        ).to_have_text("document_t")
        expect(page.get_by_role("region", name="Selected field")).to_be_hidden()
        expect(page.locator("#canvas")).to_be_focused()
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(4)
        expect(page.locator(".edge")).to_have_count(3)
        expect(remove).to_be_enabled()

        # The card's original close button still removes only that card.
        page.get_by_role("button", name="Remove document_t from canvas").click()
        expect(page.locator(".struct-node")).to_have_count(3)
        open_type(page, "history_t")
        remove.click()
        expect(page.locator(".struct-node")).to_have_count(1)
        expect(page.locator(".struct-node")).to_have_attribute(
            "data-node", records["storage_t"]["id"]
        )
        remove.click()
        expect(page.locator(".struct-node")).to_have_count(0)
        expect(page.locator(".edge")).to_have_count(0)
        expect(remove).to_be_disabled()
        expect(page.locator("#expand-all")).to_be_disabled()
        expect(page.locator("#clear-canvas")).to_be_disabled()
        expect(page.locator("#canvas")).to_be_focused()
        wait_saved(page)
        page.reload()
        expect(page.locator("#dataset")).to_be_enabled()
        expect(page.locator(".struct-node")).to_have_count(0)
        expect(remove).to_be_disabled()

        open_type(page, "document_t")
        box = page.locator(".struct-node .node-header").bounding_box()
        x, y = box["x"] + 20, box["y"] + 15
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 20, y + 20)
        page.keyboard.press("Delete")
        expect(page.locator(".struct-node")).to_have_count(0)
        expect(page.locator("#canvas")).not_to_have_class(re.compile(r"\bdragging\b"))
        page.mouse.move(x + 60, y + 60)
        page.mouse.up()
        assert not errors, errors
    print(
        "Removal passed: shared cards, selection and Inspector updates, keyboard activation, single-card close, deletion during a drag and saved graph."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
