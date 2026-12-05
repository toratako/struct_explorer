"""Theme changes preserve work and survive reloads or unavailable storage."""

from playwright.sync_api import expect

from tests.browser.support import browser_session, open_app, run_cli
from tests.browser.support.actions import (
    choose_theme,
    open_document_graph,
    open_type,
    wait_saved,
)


def run(url, chromium):
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        open_document_graph(page)
        coordinates = (
            "els => els.map(el => [el.dataset.node, el.style.left, el.style.top])"
        )
        before = page.locator(".struct-node").evaluate_all(coordinates)
        zoom = page.locator("#zoom-slider").input_value()
        for theme in ["dark", "workbench-black", "workbench"]:
            choose_theme(page, theme)
            expect(page.locator("html")).to_have_attribute("data-theme", theme)
            assert page.locator(".struct-node").evaluate_all(coordinates) == before
            expect(page.locator("#zoom-slider")).to_have_value(zoom)
            # Theme metrics can change, so connections must follow real cards.
            expect(page.locator(".edge")).to_have_count(1)
            page.wait_for_function("""() => [...document.querySelectorAll('.edge')].every(edge => {
              const target = [...document.querySelectorAll('.struct-node')]
                .find(node => node.dataset.node === edge.dataset.to);
              const path = edge.querySelector('.edge-line');
              const end = path.getPointAtLength(path.getTotalLength());
              const top = parseFloat(target.style.top);
              return end.y > top && end.y < top + target.querySelector('.node-header').offsetHeight;
            })""")
            wait_saved(page)
            page.reload()
            expect(page.locator(".struct-node")).to_have_count(2)
            expect(page.locator("html")).to_have_attribute("data-theme", theme)
        page.close()

        for setup in [
            "localStorage.setItem('struct-explorer-theme', 'unknown')",
            "Object.defineProperty(window, 'localStorage', {get() {throw new Error('blocked')}})",
        ]:
            page = browser.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script(setup)
            open_app(page, url)
            open_type(page, "document_t")
            choose_theme(page, "dark")
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")
            expect(page.locator(".struct-node")).to_have_count(1)
            page.close()
        assert not errors, errors
    print(
        "Theme checks passed: persistence, preserved graph, connection geometry, invalid/blocked storage."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
