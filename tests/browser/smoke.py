"""An exploration survives save, export/import and independent dataset switches."""

import json

from playwright.sync_api import expect

from tests.browser.support import (
    artifacts_directory,
    browser_session,
    open_app,
    run_cli,
)
from tests.browser.support.actions import (
    defer_workspace_import,
    finish_workspace_import,
    menu_action,
    open_document_graph,
    open_menu,
    select_dataset,
    wait_saved,
)


def run(url, chromium):
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        menu_action(page, "#about")
        with page.expect_popup() as opened:
            page.get_by_role("link", name="Third-party licenses", exact=True).click()
        licenses = opened.value
        for dependency in ("elkjs -", "fuse.js -", "@shikijs/core -"):
            expect(licenses.locator("body")).to_contain_text(dependency)
        expect(licenses.locator("body")).to_contain_text("Permission is hereby granted")
        licenses.close()
        page.keyboard.press("Escape")
        open_document_graph(page)
        open_menu(page)
        page.locator("#show-reserved").check()
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator(".edge")).to_have_count(1)
        expect(page.locator("#show-reserved")).to_be_checked()

        with page.expect_download() as downloaded:
            menu_action(page, "#export")
        path = artifacts_directory() / "workspace.json"
        downloaded.value.save_as(path)
        saved = json.loads(path.read_text())
        assert len(saved["nodes"]) == 2 and len(saved["edges"]) == 1
        assert saved["showReserved"] is True
        menu_action(page, "#reset")
        expect(page.locator(".struct-node, .edge")).to_have_count(0)
        wait_saved(page)
        page.reload()
        expect(page.locator("#dataset")).to_be_enabled()
        expect(page.locator(".struct-node, .edge")).to_have_count(0)
        page.locator("#import-file").set_input_files(path)
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator(".edge")).to_have_count(1)
        expect(page.locator("#show-reserved")).to_be_checked()

        page.locator("#import-file").set_input_files(
            {
                "name": "invalid.json",
                "mimeType": "application/json",
                "buffer": b'{"schemaVersion":1}',
            }
        )
        expect(page.locator("#toast.error")).to_be_visible()
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator("#show-reserved")).to_be_checked()

        select_dataset(page, "fixture-v1")
        expect(page.locator(".struct-node, .edge")).to_have_count(0)
        select_dataset(page, "fixture-v2")
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator(".edge")).to_have_count(1)
        expect(page.locator("#show-reserved")).to_be_checked()
        # Even returning to the same dataset ID replaces the active snapshot.
        # A late import must not overwrite the workspace restored in between.
        defer_workspace_import(
            page,
            {
                **saved,
                "nodes": [],
                "edges": [],
                "zOrder": [],
                "selection": None,
                "expanded": [],
            },
        )
        select_dataset(page, "fixture-v1")
        select_dataset(page, "fixture-v2")
        finish_workspace_import(page)
        expect(page.locator("#toast.error")).to_be_visible()
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator(".edge")).to_have_count(1)
        expect(page.locator("#show-reserved")).to_be_checked()
        assert not errors, errors
    print(
        "Workspace roundtrip passed: display settings, export/import, invalid import recovery and dataset isolation."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
