"""Navigate curated contents and complete declared embedding paths independently."""

from playwright.sync_api import expect

from tests.browser.support import browser_session, dataset, open_app, run_cli
from tests.browser.support.actions import (
    choose_theme,
    open_inspector,
    open_type,
    select_dataset,
    wait_saved,
)
from tests.browser.support.assertions import contrast_check
from tests.browser.support.geometry import assert_separate, positions


def run(url, chromium):
    data = dataset("fixture-v2")
    records = {r["name"]: r for r in data["records"]}
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        open_type(page, "owner_t")
        open_inspector(page)
        page.locator("#tab-relations").click()
        content = page.locator("#inspector-content")
        expect(content.locator("[data-open-type]")).to_have_count(1)
        for theme in ["workbench", "workbench-black", "dark"]:
            choose_theme(page, theme)
            contrast_check(
                page,
                ".relation-item .canonical, .relation-item .source-link, .relation-evidence",
            )
        content.locator("[data-source-file]").click()
        expect(page.locator("#source-content .target")).to_contain_text(
            "owner->items.head = item"
        )
        page.keyboard.press("Escape")
        content.get_by_role("button", name="Open item_t", exact=True).click()
        expect(page.locator(f'[data-node="{records["item_t"]["id"]}"]')).to_be_visible()
        # Opening an annotation does not draw a false C pointer edge.
        expect(page.locator(".edge")).to_have_count(0)
        expect(
            content.get_by_role("button", name="Open owner_t", exact=True)
        ).to_be_visible()
        page.locator("#clear-canvas").click()
        open_type(page, "interface_t")
        page.locator("#tab-relations").click()
        path = content.get_by_role(
            "button", name="implementation_t.base.interface", exact=True
        )
        path.focus()
        page.keyboard.press("Enter")
        expect(page.locator(".struct-node")).to_have_count(3)
        expect(page.locator(".edge")).to_have_count(2)
        expect(page.locator(".field-row.active .field-name")).to_have_text("base")
        expect(page.locator("#canvas")).to_have_attribute("aria-busy", "false")
        assert_separate(positions(page))
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(3)
        expect(page.locator(".edge")).to_have_count(2)
        select_dataset(page, "fixture-v1")
        open_type(page, "owner_t")
        page.locator("#tab-relations").click()
        expect(content.locator("[data-open-type]")).to_have_count(0)
        assert not errors, errors
    print(
        "Relations passed: evidence, separate type links, embedding path, persistence and dataset isolation."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
