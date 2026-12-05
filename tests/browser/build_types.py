"""Open C++ classes and choose a layout produced by per-file compiler settings."""

import json
import tempfile
from pathlib import Path

from playwright.sync_api import expect

from tests.browser.support import browser_session, open_app, run_cli
from tests.browser.support.actions import open_type, wait_for_navigation, wait_saved
from tools.indexer.config import resolve_config
from tools.indexer.pipeline import extract


def run(url, chromium):
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "source"
        output = Path(directory) / "data"
        source.mkdir()
        (source / "types.hpp").write_text(
            "#pragma once\nstruct Item {\n#if WIDE\nlong value;\n#else\nint value;\n#endif\n};\n"
            "class Owner { public: Item *item; };\n"
        )
        commands = []
        for wide in (0, 1):
            name = f"unit{wide}.cpp"
            (source / name).write_text('#include "types.hpp"\n')
            commands.append(
                {
                    "directory": str(source),
                    "file": name,
                    "arguments": ["c++", "-std=c++17", f"-DWIDE={wide}", "-c", name],
                }
            )
        (source / "compile_commands.json").write_text(json.dumps(commands))
        extract(
            resolve_config(
                {
                    "source": str(source),
                    "output": str(output),
                    "id": "variants",
                    "label": "Variants",
                    "compilation_database": "compile_commands.json",
                    "jobs": 1,
                }
            )
        )
        data = json.loads((output / "variants/index.json").read_text())
        owner = next(r for r in data["records"] if r["name"] == "Owner")
        large = next(
            r for r in data["records"] if r["name"] == "Item" and r["size"] == 8
        )
        small = next(
            r for r in data["records"] if r["name"] == "Item" and r["size"] == 4
        )
        errors = []
        with browser_session(chromium) as browser:
            page = browser.new_page(viewport={"width": 1600, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            open_app(page, url, fixture_output=output)
            expect(page.locator("#dataset")).to_be_enabled()
            open_type(page, "Owner")
            row = page.locator(f'[data-node="{owner["id"]}"] .field-row').filter(
                has_text="item"
            )
            row.click()
            page.locator(f'[data-open-target="{large["id"]}"]').click()
            expect(page.locator(f'[data-node="{large["id"]}"]')).to_be_visible()
            expect(page.locator(".edge")).to_have_count(1)
            wait_saved(page)
            page.reload()
            expect(page.locator(".struct-node")).to_have_count(2)
            expect(page.locator(".edge")).to_have_count(1)
            wait_for_navigation(page)
            row.click()
            page.locator(f'[data-open-target="{small["id"]}"]').click()
            expect(page.locator(f'[data-node="{small["id"]}"]')).to_be_visible()
            expect(page.locator(".edge")).to_have_count(1)
            page.locator("#referenced-by").click()
            page.locator("#type-references").get_by_role(
                "button", name="Owner.item", exact=True
            ).click()
            expect(page.locator(".field-row.active .field-name")).to_have_text("item")
            wait_saved(page)
            page.reload()
            expect(page.locator(".struct-node")).to_have_count(3)
            expect(page.locator(".edge")).to_have_count(1)
            assert not errors, errors


if __name__ == "__main__":
    run_cli(run, __doc__)
