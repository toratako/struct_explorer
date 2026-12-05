"""Check automatic arrangement, recursive expansion and references grouped by file."""

import json

from playwright.sync_api import expect

from tests.browser.support import (
    artifacts_directory,
    browser_session,
    dataset,
    open_app,
    run_cli,
    source_url,
)
from tests.browser.support.actions import (
    clear_during_expansion,
    menu_action,
    open_menu,
    open_type,
    select_dataset,
    wait_saved,
)
from tests.browser.support.fixtures import CATALOG_EDGES, CATALOG_NODES
from tests.browser.support.geometry import assert_separate, positions


def run(url, chromium):
    data = dataset("fixture-v2")
    root = next(r for r in data["records"] if r["name"] == "catalog_t")
    refs = {
        (ref["file"], ref["line"], ref["column"]): ref
        for field in root["fields"]
        for ref in data["references"].get(field["id"], [])
    }
    files = {}
    for ref in refs.values():
        files.setdefault(ref["file"], []).append(ref)
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        expect(page.locator("#dataset")).to_be_enabled()
        expect(page.locator(".struct-node")).to_have_count(0)
        auto = page.get_by_role("checkbox", name="Always auto-arrange")
        expect(auto).not_to_be_checked()
        expect(page.locator("#clear-canvas")).to_be_disabled()
        expect(page.locator("#expand-all")).to_be_disabled()
        open_type(page, "catalog_t")
        clear_during_expansion(page)
        expect(page.locator(".struct-node, .edge")).to_have_count(0)
        open_type(page, "catalog_t")
        page.locator("#zoom-slider").evaluate(
            "el => {el.value='75';el.dispatchEvent(new Event('input'));}"
        )
        auto.check()
        expect(page.locator("#zoom-slider")).to_have_value("75")
        page.locator("#expand-all").click()
        expect(page.locator(".struct-node[data-node]")).to_have_count(CATALOG_NODES)
        expect(page.locator(".edge")).to_have_count(CATALOG_EDGES)
        expect(page.locator("#zoom-slider")).to_have_value("75")
        original = positions(page)
        assert_separate(original)
        view = page.locator("#world").get_attribute("style")
        page.locator("#expand-all").click()
        assert positions(page) == original
        assert page.locator("#world").get_attribute("style") == view
        with page.expect_download() as downloaded:
            menu_action(page, "#export")
        saved = artifacts_directory() / "expanded-catalog.json"
        downloaded.value.save_as(saved)
        state = json.loads(saved.read_text())
        assert state["autoArrange"] is True and len(state["expanded"]) == CATALOG_NODES
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node[data-node]")).to_have_count(CATALOG_NODES)
        expect(auto).to_be_checked()
        assert positions(page) == original
        open_menu(page)
        page.locator("#show-reserved").check()
        assert_separate(positions(page))
        page.locator("#show-reserved").uncheck()
        assert positions(page) == original
        page.locator("#workspace-menu summary").click()

        # References must remain grouped by file and navigate to the right source.
        page.locator("#tab-references").click()
        groups = page.locator(".ref-file")
        expect(groups).to_have_count(len(files))
        expect(page.locator("#ref-count")).to_have_text(str(len(refs)))
        assert set(
            groups.evaluate_all("els => els.map(el => el.dataset.refFile)")
        ) == set(files)
        group = groups.nth(1)
        file = group.get_attribute("data-ref-file")
        group.locator("summary").focus()
        page.keyboard.press("Enter")
        expect(group).to_have_attribute("open", "")
        expect(group.locator(".ref-item")).to_have_count(len(files[file]))
        reference = group.locator(".ref-item").first
        line = reference.get_attribute("data-source-line")
        reference.click()
        expect(page.locator("#source-dialog")).to_be_visible()
        expect(page.locator("#source-external")).to_have_attribute(
            "href",
            source_url(data["meta"]["id"], file, line),
        )
        page.locator('[data-close="source-dialog"]').click()
        page.locator("#tab-detail").click()
        page.locator("#tab-references").click()
        expect(group).to_have_attribute("open", "")
        group.locator("summary").click()
        expect(group).not_to_have_attribute("open", "")
        page.locator("#tab-detail").click()
        field = next(f for f in root["fields"] if f["name"] == "management_fields")
        page.locator(f'.memory-item[data-inspect-field="{field["id"]}"]').click()
        page.locator("#field-tab-references").click()
        expect(page.locator("#inspector-content .memory-list")).to_be_visible()
        expect(
            page.locator("#field-content .ref-file[open], #field-content .ref-item")
        ).to_have_count(0)
        expect(page.locator("#field-ref-count")).to_have_text(
            str(len(data["references"][field["id"]]))
        )
        expect(page.locator("#ref-count")).to_have_text(str(len(refs)))

        # With automatic arrangement off, adding a type keeps existing positions.
        auto.uncheck()
        original = positions(page)
        open_type(page, "document_t")
        expect(page.locator(".struct-node")).to_have_count(CATALOG_NODES + 1)
        assert positions(page)[:CATALOG_NODES] == original
        auto.check()
        assert_separate(positions(page))
        page.locator("#canvas").focus()
        page.keyboard.press("Delete")
        expect(page.locator(".struct-node[data-node]")).to_have_count(CATALOG_NODES)
        assert_separate(positions(page))
        expect(auto).to_be_checked()

        # Settings are saved per dataset, and reset keeps the selected mode.
        wait_saved(page)
        select_dataset(page, "fixture-v1")
        expect(auto).not_to_be_checked()
        select_dataset(page, "fixture-v2")
        expect(page.locator(".struct-node[data-node]")).to_have_count(CATALOG_NODES)
        expect(auto).to_be_checked()
        menu_action(page, "#reset")
        expect(page.locator(".struct-node")).to_have_count(0)
        expect(auto).to_be_checked()
        expect(page.locator("#clear-canvas")).to_be_disabled()
        expect(page.locator("#expand-all")).to_be_disabled()
        expect(auto).to_be_checked()
        # Imports can have cards but no selection; selecting one enables bulk expansion.
        unselected = {
            **state,
            "nodes": [{"type": root["id"], "x": 40, "y": 40}],
            "zOrder": [root["id"]],
            "edges": [],
            "expanded": [],
            "selection": None,
            "view": {"x": 0, "y": 0, "zoom": 0.75},
            "autoArrange": False,
        }
        page.locator("#import-file").set_input_files(
            {
                "name": "unselected.json",
                "mimeType": "application/json",
                "buffer": json.dumps(unselected).encode(),
            }
        )
        expect(page.locator(".struct-node")).to_have_count(1)
        expect(auto).not_to_be_checked()
        expect(page.locator("#expand-all")).to_be_disabled()
        expect(page.locator("#remove-branch")).to_be_disabled()
        page.locator(".node-select").click()
        expect(page.locator("#expand-all")).to_be_enabled()
        expect(page.locator("#remove-branch")).to_be_enabled()
        field_filter = page.locator(f'[data-node="{root["id"]}"] [data-field-query]')
        field_filter.fill("branch_1")
        # Activate without moving the keyboard focus out of the existing card.
        page.locator("#expand-all").evaluate("button => button.click()")
        expect(page.locator(".struct-node[data-node]")).to_have_count(CATALOG_NODES)
        expect(field_filter).to_be_focused()
        expect(field_filter).to_have_value("branch_1")
        field_filter.fill("")
        expect(page.locator(".edge")).to_have_count(CATALOG_EDGES)
        expect(auto).not_to_be_checked()
        assert_separate(positions(page))
        page.locator("#clear-canvas").click()
        assert not errors, errors
    print(
        "Exploration checks passed: recursive expansion, automatic layout, persistence and source navigation."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
