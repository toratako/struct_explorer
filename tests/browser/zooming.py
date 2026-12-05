"""Trackpad pinch, wheel bursts, pointer anchors and competing view controls."""

from playwright.sync_api import expect

from tests.browser.support import browser_session, open_app, run_cli
from tests.browser.support.actions import (
    open_document_graph,
    pinch_canvas,
    wait_saved,
    wheel_canvas,
    wheel_events,
)


def view(page):
    return page.locator("#world").evaluate("""el => {
      const m = new DOMMatrix(getComputedStyle(el).transform);
      return {x: m.e, y: m.f, zoom: m.a};
    }""")


def assert_view(actual, expected):
    for key in expected:
        assert abs(actual[key] - expected[key]) < 0.001, (actual, expected)


def run(url, chromium):
    with browser_session(chromium) as browser:
        page = browser.new_page(
            viewport={"width": 1440, "height": 1000}, reduced_motion="reduce"
        )
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        open_document_graph(page)
        page.locator("#zoom-reset").click()
        canvas = page.locator("#canvas").bounding_box()
        x, y = canvas["width"] * 0.3, canvas["height"] * 0.4
        client_x, client_y = canvas["x"] + x, canvas["y"] + y

        def anchor():
            current = view(page)
            return (
                (x - current["x"]) / current["zoom"],
                (y - current["y"]) / current["zoom"],
            )

        # Use a browser-generated pinch, including its real ctrl+wheel deltas.
        before = anchor()
        pinch_canvas(page, client_x, client_y, 1.5)
        assert abs(view(page)["zoom"] - 1.5) < 0.005
        assert all(abs(a - b) < 0.01 for a, b in zip(before, anchor()))
        assert page.evaluate("visualViewport.scale") == 1
        pinch_canvas(page, client_x, client_y, 1 / 1.5)
        assert abs(view(page)["zoom"] - 1) < 0.005

        # Wheel anchors must follow the canvas when controls or resizing move it.
        for change in ["none", "close-index", "resize"]:
            if change == "close-index":
                page.locator("#close-index").click()
            elif change == "resize":
                page.set_viewport_size({"width": 1100, "height": 900})
            canvas = page.locator("#canvas").bounding_box()
            x, y = canvas["width"] * 0.3, canvas["height"] * 0.4
            client_x, client_y = canvas["x"] + x, canvas["y"] + y
            before = anchor()
            previous_zoom = view(page)["zoom"]
            wheel_canvas(page, client_x, client_y, 120)
            assert view(page)["zoom"] < previous_zoom
            assert all(abs(a - b) < 0.01 for a, b in zip(before, anchor()))

        # A burst must preserve all changing anchors, including a reversal after
        # hitting a zoom limit. Summing deltas or keeping only the last loses this.
        events = [
            {"deltaY": -1000, "clientX": client_x, "clientY": client_y},
            {"deltaY": 140, "clientX": client_x + 60, "clientY": client_y + 40},
            {"deltaY": 1000, "clientX": client_x - 20, "clientY": client_y + 70},
            {"deltaY": -180, "clientX": client_x + 30, "clientY": client_y - 20},
        ]
        page.locator("#zoom-reset").click()
        wheel_events(page, events, per_frame=True)
        paced = view(page)
        page.locator("#zoom-reset").click()
        wheel_events(page, events)
        assert_view(view(page), paced)
        wait_saved(page)
        page.reload()
        expect(page.locator(".struct-node")).to_have_count(2)
        assert_view(view(page), paced)

        # A queued wheel paint cannot restore a view superseded by the slider.
        canvas = page.locator("#canvas").bounding_box()
        immediate = wheel_events(
            page,
            [
                {
                    "deltaY": -120,
                    "clientX": canvas["x"] + canvas["width"] / 2,
                    "clientY": canvas["y"] + canvas["height"] / 2,
                }
            ],
            slider_after=75,
        )
        assert page.locator("#world").evaluate("el => el.style.transform") == immediate
        assert abs(view(page)["zoom"] - 0.75) < 0.001
        assert not errors, errors
    print(
        "Zoom input checks passed: native pinch scale, wheel anchors, ordered bursts, clamping, persistence and slider interruption."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
