"""Source highlighting, lazy loading, fallback and async dialog regressions."""

import json
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect

from tests.browser.support import (
    browser_session,
    open_app,
    run_cli,
    source_snapshot,
    source_url,
)
from tests.browser.support.actions import open_type, select_dataset
from tests.browser.support.assertions import contrast_check
from tests.browser.support.fixtures import fixture_directory

HIGHLIGHT = re.compile(
    r"/(?:assets/highlight-[^/]+\.js|src/source/highlight\.ts)(?:\?|$)"
)


def open_source(page):
    button = page.locator(".node-footer [data-source-file]").first
    source = button.get_attribute("data-source-file")
    line = int(button.get_attribute("data-source-line"))
    button.click()
    expect(page.locator(".source-line.target .line-number")).to_have_text(str(line))
    return source


def rendered_lines(page):
    return page.locator(".source-code").evaluate_all(
        r"blocks => blocks.flatMap(el => el.textContent.split('\n'))"
    )


def run(url, chromium):
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if urlsplit(route.request.url).netloc == urlsplit(url).netloc
                else route.abort()
            ),
        )
        open_app(page, url)
        open_type(page, "document_t")
        source = open_source(page)
        expect(page.locator(".source-code span").first).to_be_attached()
        external = page.locator("#source-external")
        line = page.locator(".source-line.target .line-number").inner_text()
        expect(external).to_have_attribute(
            "href",
            source_url("fixture-v2", source, line),
        )
        page.context.route(
            urlsplit(external.get_attribute("href"))
            ._replace(path="/**", query="", fragment="")
            .geturl(),
            lambda route: route.fulfill(content_type="text/html", body="Source"),
        )
        with page.expect_popup() as opened:
            external.click()
        popup = opened.value
        expect(popup).to_have_url(external.get_attribute("href"))
        popup.close()
        expect(page.locator("#source-dialog")).to_be_visible()
        assert rendered_lines(page) == source_snapshot("fixture-v2", source)
        expect(page.locator(".source-line.target")).to_be_in_viewport()
        minimum = contrast_check(page, ".source-code span, .line-number")
        page.keyboard.press("Escape")
        open_source(page)
        expect(page.locator(".source-code span").first).to_be_attached()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        expect(external).to_be_in_viewport()
        expect(page.get_by_role("button", name="Close source")).to_be_in_viewport()
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 1440, "height": 900})
        select_dataset(page, "fixture-v1")
        open_type(page, "document_t")
        source = open_source(page)
        expect(page.locator(".source-code span").first).to_be_attached()
        line = page.locator(".source-line.target .line-number").inner_text()
        expect(external).to_have_attribute(
            "href",
            source_url("fixture-v1", source, line),
        )
        assert rendered_lines(page) == source_snapshot("fixture-v1", source)
        assert all(
            urlsplit(request).netloc == urlsplit(url).netloc for request in requests
        )
        page.close()

        # An excluded source remains readable, and switching datasets restores
        # the external link when the same path is not excluded there.
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "data"
            shutil.copytree(fixture_directory(), output)
            manifest_path = output / "manifest.json"
            manifest = json.loads(manifest_path.read_text())
            current = next(
                entry for entry in manifest["datasets"] if entry["id"] == "fixture-v2"
            )
            current["sourceLink"]["exclude"] = [source]
            manifest_path.write_text(json.dumps(manifest))
            page = browser.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            open_app(page, url, fixture_output=output)
            open_type(page, "document_t")
            excluded_source = open_source(page)
            expect(page.locator("#source-external")).to_be_hidden()
            assert page.locator("#source-external").get_attribute("href") is None
            assert rendered_lines(page) == source_snapshot(
                "fixture-v2", excluded_source
            )
            page.keyboard.press("Escape")
            select_dataset(page, "fixture-v1")
            open_type(page, "document_t")
            open_source(page)
            expect(page.locator("#source-external")).to_be_visible()
            page.close()

        # Plain source is available even if the optional bundle cannot load.
        page = browser.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route(HIGHLIGHT, lambda route: route.abort())
        open_app(page, url)
        open_type(page, "document_t")
        source = open_source(page)
        expect(page.locator(".source-line.target")).to_be_in_viewport()
        assert rendered_lines(page) == source_snapshot("fixture-v2", source)
        page.close()

        # A delayed bundle must highlight the current dialog, with source text
        # kept literal even when it contains HTML-like strings and comments.
        page = browser.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        pending = []
        page.route(HIGHLIGHT, lambda route: pending.append(route))
        open_app(page, url)
        open_type(page, "document_t")
        with page.expect_request(HIGHLIGHT):
            source = open_source(page)
        page.keyboard.press("Escape")
        fixture = [
            "/* <img src=x onerror=alert(1)> */",
            'char *s = "<script>alert(1)</script>";',
            "",
            "/* across the file",
            *(["continued comment"] * 128),
            "continued comment with a unique phrase",
            *(["continued comment"] * 127),
            "*/ int end;",
            "",
        ]
        page.route("**/sources/*.json*", lambda route: route.fulfill(json=fixture))
        alternate = "read.c"
        button = page.locator(".node-footer [data-source-file]").first
        button.evaluate(
            """(button, source) => {
          button.dataset.sourceFile = source;
          button.dataset.sourceLine = '2';
          button.click();
        }""",
            alternate,
        )
        expect(page.locator(".source-line.target .line-number")).to_have_text("2")
        assert pending
        pending[0].continue_()
        expect(page.locator(".source-code span").first).to_be_attached()
        expect(page.locator("#source-title")).to_contain_text(alternate)
        expect(page.locator("#source-external")).to_have_attribute(
            "href",
            source_url("fixture-v2", alternate, 2),
        )
        assert rendered_lines(page) == fixture
        expect(
            page.locator("#source-content img, #source-content script")
        ).to_have_count(0)
        expect(page.locator(".source-line.target")).to_be_in_viewport()
        # Find and select text in a distant page before its color pass runs.
        assert page.evaluate("window.find('with a unique phrase')")
        # Newly exposed lines acquire colors with the preceding comment context.
        end = page.locator(".source-code").filter(has_text="*/ int end;")
        end.scroll_into_view_if_needed()
        expect(end).to_be_in_viewport()
        comment = end.locator("span").filter(has_text="*/")
        keyword = end.locator("span").filter(has_text="int")
        expect(keyword).to_be_visible()
        assert page.evaluate("getSelection().toString()") == "with a unique phrase"
        assert comment.evaluate("el => getComputedStyle(el).color") == page.locator(
            ".source-code span"
        ).first.evaluate("el => getComputedStyle(el).color")
        assert keyword.evaluate("el => getComputedStyle(el).color") != comment.evaluate(
            "el => getComputedStyle(el).color"
        )
        # The gutter preserves the height of an empty final line.
        button.evaluate(
            "(button, line) => { button.dataset.sourceLine = line; button.click(); }",
            len(fixture),
        )
        last = page.locator(".source-line.target")
        expect(last.locator(".line-number")).to_have_text(str(len(fixture)))
        expect(last.locator(".source-code")).to_have_text("")
        expect(last).to_be_in_viewport()
        assert not errors, errors
    print(
        f"Source checks passed: literal text, local assets, versions, fallback, async dialog, mobile; contrast >= {minimum:.2f}:1."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
