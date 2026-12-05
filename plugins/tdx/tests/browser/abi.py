"""Retired ABI tables are not fetched, even from an older dataset manifest."""

import json

from playwright.sync_api import expect

from tests.browser.support import browser_session, open_app, run_cli
from tests.browser.support.actions import open_type
from tests.browser.support.fixtures import fixture_directory


def run(url, chromium):
    manifest = json.loads((fixture_directory() / "manifest.json").read_text())
    for entry in manifest["datasets"]:
        entry["plugins"] = {"tdx-abi": "plugins/abi.json"}
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        open_app(page, url)
        expect(page.locator("#dataset")).to_be_enabled()
        page.route("**/data/manifest.json", lambda route: route.fulfill(json=manifest))
        page.reload()
        expect(page.locator("#toast.error")).to_be_visible()
        open_type(page, "management_t")
        page.locator(".field-row").filter(
            has=page.get_by_text("fatal", exact=True)
        ).click()
        expect(page.locator("#field-tab-tdx-abi")).to_have_count(0)
        expect(page.locator(".struct-node")).to_have_count(1)
        assert not any("plugins/abi.json" in request for request in requests), requests
    print("Retired ABI extension is not loaded from older manifests.")


if __name__ == "__main__":
    run_cli(run, __doc__)
