"""Trace incoming type references from the toolbar without losing the workspace."""

import json

from playwright.sync_api import expect

from tests.browser.support import (
    browser_session,
    dataset,
    open_app,
    run_cli,
)
from tests.browser.support.actions import choose_theme, select_dataset, wait_saved
from tests.browser.support.assertions import contrast_check
from tests.browser.support.geometry import (
    assert_centered,
    assert_in_view,
    assert_separate,
    positions,
)


def run(url, chromium):
    data = dataset("fixture-v2")
    records = {r["name"]: r for r in data["records"]}
    policy = records["access_policy_t"]
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1800, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        expect(page.locator("#dataset")).to_be_enabled()
        expect(page.locator(".struct-node")).to_have_count(0)

        def load(auto=False, method="standard"):
            fixture = {
                "schemaVersion": 1,
                "dataset": data["meta"]["id"],
                "commit": data["meta"]["commit"],
                "nodes": [{"type": policy["id"], "x": 650, "y": 300}],
                "zOrder": [policy["id"]],
                "edges": [],
                "selection": {"type": policy["id"], "field": None},
                "view": {"x": 0, "y": 0, "zoom": 0.8},
                "expanded": [],
                "showReserved": False,
                "autoArrange": auto,
                "layoutMethod": method,
            }
            page.locator("#import-file").set_input_files(
                {
                    "name": "references.json",
                    "mimeType": "application/json",
                    "buffer": json.dumps(fixture).encode(),
                }
            )
            expect(page.locator(".struct-node")).to_have_count(1)
            expect(page.locator("#referenced-by-count")).to_have_text("2")
            expect(page.locator("#canvas")).to_have_attribute("aria-busy", "false")

        button = page.locator("#referenced-by")
        popup = page.locator("#type-references")
        policy_card = page.locator(f'[data-node="{policy["id"]}"]')
        request_id = records["access_request_t"]["id"]
        request_heading = popup.locator(
            f'.type-reference-group[data-reference-owner="{request_id}"] h3'
        )
        request_index = page.locator(f'#types [data-type="{request_id}"]')
        presence_style = """el => {
          const style = getComputedStyle(el);
          return [style.backgroundColor, style.boxShadow];
        }"""
        load()
        original = positions(page)
        button.click()
        expect(popup).to_be_visible()
        expect(button).to_have_attribute("aria-expanded", "true")
        expect(page.locator("#type-references-title")).to_have_text(policy["name"])
        expect(popup.locator(".type-reference-group")).to_have_count(2)
        expect(
            popup.get_by_role(
                "button", name="access_request_t.access_policy", exact=True
            )
        ).to_be_visible()
        expect(
            popup.get_by_role("button", name="audit_entry_t.policy", exact=True)
        ).to_be_visible()
        expect(popup.locator(".type-reference").first).to_be_focused()
        absent_style = request_heading.evaluate(presence_style)
        # Escape closes just this popover and restores its trigger.
        page.keyboard.press("Escape")
        expect(popup).to_be_hidden()
        expect(button).to_be_focused()
        expect(button).to_have_attribute("aria-expanded", "false")
        expect(page.locator("#inspector-panel")).to_be_visible()
        expect(page.locator("#type-panel")).to_be_visible()
        page.keyboard.press("Enter")
        expect(popup).to_be_visible()
        page.keyboard.press("Delete")
        expect(page.locator(".struct-node")).to_have_count(1)
        page.keyboard.press("Escape")
        button.click()
        page.locator("#canvas").click(position={"x": 10, "y": 100})
        expect(popup).to_be_hidden()
        # Field selection keeps the containing card as the query target.
        policy_card.locator(".field-row").filter(has_text="raw").click()
        expect(page.locator("#referenced-by-count")).to_have_text("2")
        button.click()
        popup.get_by_role(
            "button", name="access_request_t.access_policy", exact=True
        ).click()
        expect(popup).to_be_hidden()
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator(".edge")).to_have_count(1)
        expect(page.locator(".field-row.active .field-name")).to_have_text(
            "access_policy"
        )
        expect(page.locator(".field-row.active")).to_be_focused()
        expect(page.locator(".edge.active")).to_have_count(1)
        expect(page.locator("#zoom-slider")).to_have_value("80")
        opened = positions(page)
        assert opened[0] == original[0]
        assert_separate(opened)
        assert_in_view(page, page.locator(".field-row.active"))
        assert_centered(page, page.locator(".field-row.active"))
        expect(button).to_be_disabled()
        expect(page.locator("#referenced-by-count")).to_have_text("0")
        # Existing nodes and edges are reused; only the clicked parent is added.
        for name in [
            "access_request_t.access_policy",
            "audit_entry_t.policy",
        ]:
            policy_card.locator(".node-select").click()
            button.click()
            popup.get_by_role("button", name=name, exact=True).click()
        expect(page.locator(".struct-node")).to_have_count(3)
        expect(page.locator(".edge")).to_have_count(2)
        expect(page.locator(".field-row.active .field-name")).to_have_text("policy")
        assert positions(page)[:2] == opened
        assert_separate(positions(page))
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(3)
        expect(page.locator(".edge")).to_have_count(2)
        expect(page.locator(".field-row.active .field-name")).to_have_text("policy")
        expect(page.locator("#zoom-slider")).to_have_value("80")
        # Present owners use the same visual cue as All Types in every theme.
        policy_card.locator(".node-select").click()
        for theme in ["workbench-black", "dark", "workbench"]:
            choose_theme(page, theme)
            button.click()
            expect(popup).to_be_visible()
            assert request_heading.evaluate(presence_style) == request_index.evaluate(
                presence_style
            )
            contrast_check(
                page,
                ".type-reference-group h3, .type-reference span, .type-reference small, .type-reference-location",
            )
            page.keyboard.press("Escape")
        assert request_heading.evaluate(presence_style) != absent_style
        # Removing another card must refresh presence even if selection is unchanged.
        page.locator(f'[data-node="{request_id}"] .node-close').click()
        expect(page.locator(".struct-node")).to_have_count(2)
        button.click()
        expect(popup).to_be_visible()
        assert request_heading.evaluate(presence_style) == absent_style
        page.keyboard.press("Escape")
        # Automatic layouts keep the chosen field and zoom after async completion.
        for method in ["standard", "network-simplex"]:
            load(auto=True, method=method)
            button.click()
            popup.get_by_role(
                "button", name="access_request_t.access_policy", exact=True
            ).click()
            expect(page.locator("#canvas")).to_have_attribute("aria-busy", "false")
            expect(page.locator(".edge")).to_have_count(1)
            expect(page.locator("#zoom-slider")).to_have_value("80")
            assert_in_view(page, page.locator(".field-row.active"))
            assert_centered(page, page.locator(".field-row.active"))
            assert_separate(positions(page))
        # The reference chooser remains usable without covering the selected field.
        load()
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 320, "height": 568})
        button.click()
        expect(popup).to_be_visible()
        bounds = popup.bounding_box()
        assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= 320
        assert bounds["y"] >= 0 and bounds["y"] + bounds["height"] <= 568
        page.keyboard.press("Escape")
        button.click()
        popup.get_by_role(
            "button", name="access_request_t.access_policy", exact=True
        ).click()
        expect(page.locator(".field-row.active")).to_be_focused()
        expect(page.locator("#canvas")).not_to_have_attribute("inert", "")
        page.locator("#clear-canvas").click()
        expect(button).to_be_disabled()
        expect(page.locator("#referenced-by-count")).to_be_empty()
        # Changing datasets discards the previous reverse index and popup.
        load()
        button.click()
        select_dataset(page, "fixture-v1")
        expect(popup).to_be_hidden()
        assert page.locator("#type-references-title").inner_text() != policy["name"]
        assert not errors, errors
    print(
        "Type references passed: reverse discovery, selection, placement, reuse, persistence, layouts, keyboard, mobile and dataset changes."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
