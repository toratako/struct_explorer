"""Search results open the matching type or field and refresh with the dataset."""

from playwright.sync_api import expect

from tests.browser.support import browser_session, dataset, open_app, run_cli
from tests.browser.support.actions import select_dataset, select_middle_index_type


def run(url, chromium):
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        expect(page.locator("#dataset")).to_be_enabled()
        search = page.locator("#search")
        results = page.locator("#types .type-button")
        search.fill("cache_entyr_t")
        results.first.click()
        expect(page.locator("#selection-summary .selection-title")).to_have_text(
            "cache_entry_t"
        )

        for query in ["catalog_t child_indx_3", "^catalog =child_index_3"]:
            search.fill(query)
            expect(results).to_have_count(1)
            expect(results.locator("mark").first).to_be_visible()
            results.first.click()
            expect(page.locator(".field-row.active .field-name")).to_have_text(
                "child_index_3"
            )

        search.fill("^document =reserved")
        results.first.click()
        expect(page.locator(".field-row.active.reserved .field-name")).to_have_text(
            "reserved"
        )

        # Give the next version a name absent from the current search index.
        previous = dataset("fixture-v1")
        cache = next(r for r in previous["records"] if r["name"] == "cache_entry_t")
        cache["aliases"].append("prior_cache")
        # Browse far enough down the index to cross its initial viewport.
        for i in range(650):
            name = f"catalog_example_{i}_t"
            previous["records"].append(
                {
                    **cache,
                    "id": name,
                    "name": name,
                    "tag": "",
                    "aliases": [],
                    "fields": [],
                }
            )
        # Keep late fields searchable when one declaration spans transfer batches.
        owner = previous["records"][-1]
        scalar = next(r for r in previous["records"] if r["name"] == "large_record_t")[
            "fields"
        ][0]
        owner["fields"] = [
            {**scalar, "id": f"word_{i}", "name": f"word_{i}", "offsetBits": i * 32}
            for i in range(2200)
        ]
        owner["size"] = len(owner["fields"]) * 4
        page.route(
            "**/data/fixture-v1/index.json", lambda route: route.fulfill(json=previous)
        )
        select_dataset(page, "fixture-v1")
        expect(search).to_have_value("")
        name = select_middle_index_type(page)
        expect(page.locator("#selection-summary .selection-title")).to_have_text(name)
        search.fill("^catalog_example_")
        expect(page.locator("#result-label")).to_have_text("650 RESULTS")
        name = select_middle_index_type(page)
        expect(page.locator("#selection-summary .selection-title")).to_have_text(name)
        search.fill("=prior_cache")
        expect(results).to_have_count(1)
        results.first.click()
        expect(page.locator("#selection-summary .selection-title")).to_have_text(
            "cache_entry_t"
        )
        search.fill("=word_2199")
        results.first.click()
        expect(
            page.locator(f'[data-node="{owner["id"]}"] .field-row.active .field-name')
        ).to_have_text("word_2199")

        # Hold the next page until Tab has requested focus, then lose its worker.
        page.evaluate("""() => {
          const send = Worker.prototype.postMessage;
          Worker.prototype.postMessage = function(message, ...args) {
            if (message?.start !== undefined) {
              window.failSearchPage = () => {
                Worker.prototype.postMessage = send;
                this.dispatchEvent(new ErrorEvent("error", { cancelable: true }));
              };
              return;
            }
            return send.call(this, message, ...args);
          };
        }""")
        search.fill("^catalog_example_")
        expect(page.locator("#result-label")).to_have_text("650 RESULTS")
        pages = page.locator("#types .catalog-page")
        boundary = pages.first.get_by_role("button").last
        boundary.focus()
        boundary.press("Tab")
        page.evaluate("window.failSearchPage()")
        following = pages.nth(1).get_by_role("button").first
        expect(following).to_be_focused()
        following.press("Shift+Tab")
        expect(boundary).to_be_focused()
        assert not errors, errors
    print(
        "Search integration passed: type/field selection, reserved fields, highlights and index replacement."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
