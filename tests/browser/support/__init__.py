"""Shared browser lifetime, command-line arguments and snapshot fixtures."""

import argparse
import os
import sys
import traceback
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright

from .fixtures import dataset as dataset
from .fixtures import open_app as open_app
from .fixtures import source_snapshot as source_snapshot
from .fixtures import source_url as source_url

ROOT = Path(__file__).parents[3]


@contextmanager
def browser_session(chromium):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium, headless=True)
        try:
            yield browser
        except Exception:
            try:
                save_failure(browser)
            except Exception as error:
                print(
                    f"Could not save browser failure artifacts: {error}",
                    file=sys.stderr,
                )
            raise
        finally:
            browser.close()


def run_cli(run, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--chromium", help="Use an existing browser instead of Playwright Chromium"
    )
    args = parser.parse_args()
    run(args.url, args.chromium)


def artifacts_directory():
    directory = Path(os.environ.get("TEST_RESULTS_DIR", ROOT / "test-results"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def save_failure(browser):
    directory = artifacts_directory() / "failures" / Path(sys.argv[0]).stem
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
    for context_index, context in enumerate(browser.contexts):
        for page_index, page in enumerate(context.pages):
            if page.is_closed():
                continue
            prefix = directory / f"context-{context_index}-page-{page_index}"
            try:
                page.screenshot(path=f"{prefix}.png", timeout=5000)
                Path(f"{prefix}.html").write_text(page.content(), encoding="utf-8")
            except Exception as error:
                print(f"Could not capture {page.url}: {error}", file=sys.stderr)
