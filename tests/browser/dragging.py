"""Real mouse and touch drags across the whole card heading, in both themes."""

import re

from playwright.sync_api import expect

from tests.browser.support import browser_session, open_app, run_cli
from tests.browser.support.actions import (
    open_document_graph,
    open_menu,
    wait_for_navigation,
    wait_saved,
)


def position(card):
    return card.evaluate("el => [parseFloat(el.style.left), parseFloat(el.style.top)]")


def point(handle):
    rect = handle.bounding_box()
    return rect["x"] + 20, rect["y"] + rect["height"] / 2


def drag(page, card, handle, dx, dy):
    before = position(card)
    view = page.locator("#world").get_attribute("style")
    x, y = point(handle)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=4)
    expect(page.locator("#canvas")).to_have_class(re.compile(r"\bdragging\b"))
    page.mouse.up()
    expect(page.locator("#canvas")).not_to_have_class(re.compile(r"\bdragging\b"))
    after = position(card)
    assert abs(after[0] - before[0] - dx) < 1, (before, after, dx)
    assert abs(after[1] - before[1] - dy) < 1, (before, after, dy)
    assert page.locator("#world").get_attribute("style") == view


def run(url, chromium):
    errors = []
    with browser_session(chromium) as browser:
        for theme in ["dark", "workbench"]:
            page = browser.new_page(
                viewport={"width": 1440, "height": 1000}, has_touch=True
            )
            page.on("pageerror", lambda error: errors.append(str(error)))
            open_app(page, url)
            open_document_graph(page)
            open_menu(page)
            page.locator("#theme").select_option(theme)
            page.locator("#workspace-menu summary").click()
            page.locator("#close-index").click()
            page.locator("#close-inspector").click()
            page.locator("#zoom-reset").click()
            wait_for_navigation(page)
            expect(page.locator("#zoom-value")).to_have_text("100%")
            card = page.locator(".struct-node").first
            title = card.locator(".node-select")
            original = position(card)

            # A normal click still selects and focuses the title; hand jitter
            # cannot move a card. Keyboard activation remains a native button.
            x, y = point(title)
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 2, y + 1)
            page.mouse.up()
            assert position(card) == original
            expect(card).to_have_class(re.compile(r"\bselected\b"))
            expect(title).to_be_focused()
            page.keyboard.press("Enter")
            expect(title).to_be_focused()
            assert position(card) == original

            # The type name, kind and metadata are all real drag surfaces.
            drag(page, card, title, 60, 40)
            drag(page, card, card.locator(".node-eyebrow > span"), -35, 20)
            drag(page, card, card.locator(".node-meta"), 25, -30)

            # Releasing a captured drag over a field cannot expand that field.
            field = card.locator(".field-row.linked").first.bounding_box()
            before_count = page.locator(".struct-node").count()
            x, y = point(title)
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 30, y + 20)
            page.mouse.move(field["x"] + 100, field["y"] + 20)
            page.mouse.up()
            expect(page.locator(".struct-node")).to_have_count(before_count)
            expect(card.locator(".field-row.active")).to_have_count(0)

            # Cancellation ends movement and releases the grabbing appearance.
            x, y = point(title)
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 20, y + 20)
            cancelled = position(card)
            page.locator("#canvas").dispatch_event("pointercancel", {"pointerId": 1})
            page.mouse.move(x + 40, y + 40)
            page.mouse.up()
            assert position(card) == cancelled
            expect(page.locator("#canvas")).not_to_have_class(
                re.compile(r"\bdragging\b")
            )

            # Touch uses the same heading, without scrolling or text selection.
            before = position(card)
            x, y = point(title)
            touch = page.context.new_cdp_session(page)
            touch.send(
                "Input.dispatchTouchEvent",
                {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]},
            )
            touch.send(
                "Input.dispatchTouchEvent",
                {"type": "touchMove", "touchPoints": [{"x": x + 40, "y": y - 30}]},
            )
            touch.send(
                "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
            )
            after = position(card)
            assert abs(after[0] - before[0] - 40) < 1, (before, after)
            assert abs(after[1] - before[1] + 30) < 1, (before, after)
            assert page.evaluate("String(getSelection())") == ""
            touch.detach()

            wait_saved(page)
            saved = position(card)
            page.reload()
            expect(page.locator(".struct-node")).to_have_count(2)
            assert position(page.locator(".struct-node").first) == saved
            # Closing is an independent action, never a drag start.
            page.locator("#close-index").click()
            page.locator("#close-inspector").click()
            page.locator("#zoom-reset").click()
            wait_for_navigation(page)
            page.locator(".node-close").first.click()
            expect(page.locator(".struct-node")).to_have_count(1)
            page.close()
        assert not errors, errors
    print(
        "Heading drag checks passed: title/kind/metadata, mouse/touch, click/keyboard, jitter, cancellation, capture, close, persistence; both themes."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
