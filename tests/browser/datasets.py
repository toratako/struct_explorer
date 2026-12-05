"""Display a generated custom dataset and restore saved work."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect

from tests.browser.support import ROOT, browser_session, run_cli
from tests.browser.support.actions import (
    menu_action,
    open_menu,
    open_type,
    select_dataset,
    wait_for_navigation,
    wait_saved,
)
from tools.indexer.config import resolve_config
from tools.indexer.pipeline import extract


def run(url, chromium):
    errors = []
    with (
        tempfile.TemporaryDirectory() as temporary,
        browser_session(chromium) as browser,
    ):
        output = Path(temporary)
        for id_, options in [
            (
                "example",
                {
                    "license": "COPYING",
                    "source_url_template": "https://code.example.org/sample/-/blob/{revision}/{path}#L{line}",
                    "source_revision": "release/v1",
                    "source_label": "Browse code",
                },
            ),
            ("local", {}),
        ]:
            config = resolve_config(
                {
                    "source": str(ROOT / "tests/fixtures/sample"),
                    "output": str(output),
                    "id": id_,
                    "label": id_.title(),
                    "headers": ["types.h"],
                    "include_dirs": ["."],
                    **options,
                }
            )
            if id_ == "example":
                with patch("tools.indexer.snapshot.GZIP_MIN_BYTES", 0):
                    extract(config)
            else:
                extract(config)
        manifest_path = output / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["app"] = {"name": "Example Type Explorer", "shortName": "Models"}
        manifest["datasets"].sort(key=lambda entry: entry["id"])
        # Dataset paths, rather than IDs, determine where snapshots are served.
        (output / "snapshots").mkdir()
        (output / "example").rename(output / "snapshots/example")
        manifest["datasets"][0]["path"] = "snapshots/" + manifest["datasets"][0]["path"]
        manifest["datasets"][0]["license"] = "snapshots/example/LICENSE.txt"
        manifest["datasets"][0]["label"] = "example renamed"
        manifest["datasets"].reverse()
        manifest_path.write_text(json.dumps(manifest))

        def serve(route):
            relative = unquote(urlsplit(route.request.url).path.split("/data/", 1)[1])
            path = (output / relative).resolve()
            if path.is_relative_to(output) and path.is_file():
                route.fulfill(path=str(path))
            else:
                route.fulfill(status=404, body="Missing fixture")

        def new_page():
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/data/**", serve)
            return page

        page = new_page()
        page.goto(url)
        expect(page.locator("#dataset")).to_have_value("example")
        expect(page.locator("#dataset option")).to_have_text(
            ["example renamed", "Local"]
        )
        expect(page).to_have_title("Example Type Explorer")
        expect(page.get_by_role("combobox", name="Dataset", exact=True)).to_be_enabled()
        expect(page.locator(".struct-node")).to_have_count(0)
        open_type(page, "Node")
        page.locator(".field-row").filter(
            has=page.get_by_text("payload", exact=True)
        ).click()
        expect(page.locator(".struct-node")).to_have_count(2)
        expect(page.locator(".edge")).to_have_count(1)
        page.locator("#tab-references").click()
        page.locator(".ref-file summary").first.click()
        page.locator(".ref-item").first.click()
        expect(page.locator(".source-line.target")).to_contain_text(
            "node->payload.count"
        )
        expect(page.locator("#source-external")).to_have_text("Browse code")
        expect(page.locator("#source-title")).to_contain_text("example renamed")
        expect(page.locator("#source-external")).to_have_attribute(
            "href", "https://code.example.org/sample/-/blob/release%2Fv1/sample.c#L5"
        )
        page.keyboard.press("Escape")
        menu_action(page, "#data-info")
        license_link = page.get_by_role("link", name="Source license", exact=True)
        expect(license_link).to_have_attribute(
            "href", "data/snapshots/example/LICENSE.txt"
        )
        page.keyboard.press("Escape")
        page.locator("#tab-detail").click()

        select_dataset(page, "local")
        wait_saved(page)
        open_type(page, "Node")
        page.locator(".node-footer [data-source-file]").first.click()
        expect(page.locator(".source-code").first).to_be_attached()
        expect(page.locator("#source-external")).to_be_hidden()
        expect(page.locator("#source-external")).not_to_have_attribute("href")
        page.keyboard.press("Escape")
        menu_action(page, "#data-info")
        expect(
            page.get_by_role("link", name="Source license", exact=True)
        ).to_have_count(0)
        page.keyboard.press("Escape")
        select_dataset(page, "example")
        expect(page.locator(".struct-node")).to_have_count(2)
        page.locator(".node-footer [data-source-file]").first.click()
        expect(page.locator("#source-external")).to_be_visible()
        expect(page.locator("#source-external")).to_have_text("Browse code")
        page.close()

        # Restore saved work and preferences, then persist edits across reloads.
        data = json.loads((output / "local/index.json").read_text())
        node = next(record for record in data["records"] if record["name"] == "Node")
        saved = {
            "schemaVersion": 1,
            "dataset": "local",
            "commit": data["meta"]["commit"],
            "nodes": [{"type": node["id"], "x": 50, "y": 80}],
            "zOrder": [node["id"]],
            "edges": [],
            "selection": {"type": node["id"], "field": None},
            "view": {"x": 0, "y": 0, "zoom": 0.75},
            "expanded": [],
            "showReserved": False,
            "autoArrange": False,
            "layoutMethod": "standard",
        }
        current_key = f"struct-explorer-v1:local:{data['meta']['commit']}"
        page = new_page()
        page.goto(url)
        wait_saved(page)
        page.evaluate(
            """([key, saved]) => {
                localStorage.setItem(key, JSON.stringify(saved));
                localStorage.setItem('struct-explorer-dataset', 'local');
                localStorage.setItem('struct-explorer-theme', 'dark');
            }""",
            [current_key, saved],
        )
        page.reload()
        expect(page.locator("#dataset")).to_have_value("local")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        expect(page.locator("#zoom-slider")).to_have_value("75")
        wait_saved(page)
        restored = page.evaluate(
            "key => JSON.parse(localStorage.getItem(key))", current_key
        )
        assert restored == saved
        assert page.evaluate("localStorage.getItem('struct-explorer-theme')") == "dark"
        page.locator("#zoom-reset").click()
        wait_for_navigation(page)
        open_menu(page)
        page.locator("#theme").select_option("workbench")
        page.locator("#workspace-menu summary").click()
        wait_saved(page)
        page.reload()
        expect(page.locator("#zoom-slider")).to_have_value("100")
        expect(page.locator("html")).to_have_attribute("data-theme", "workbench")
        select_dataset(page, "example")
        wait_saved(page)
        page.reload()
        expect(page.locator("#dataset")).to_have_value("example")
        assert not errors, errors
    print(
        "Generic dataset checks passed: generated C data, page title, custom snapshot paths, source URLs, optional license/links, version switches and storage restoration."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
