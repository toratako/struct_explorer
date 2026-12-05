"""Card measurements and viewport assertions shared by browser scenarios."""

from .actions import wait_for_navigation


def positions(page):
    wait_for_navigation(page)
    return page.locator(".struct-node").evaluate_all(
        "els => els.map(el => ({id: el.dataset.node, x: parseFloat(el.style.left), "
        "y: parseFloat(el.style.top), width: el.offsetWidth, height: el.offsetHeight}))"
    )


def assert_separate(cards):
    for i, a in enumerate(cards):
        for b in cards[i + 1 :]:
            assert (
                a["x"] + a["width"] <= b["x"]
                or b["x"] + b["width"] <= a["x"]
                or a["y"] + a["height"] <= b["y"]
                or b["y"] + b["height"] <= a["y"]
            ), (a, b)


def assert_in_view(page, element):
    wait_for_navigation(page)
    rect = element.bounding_box()
    canvas = page.locator("#canvas").bounding_box()
    controls = page.locator(".zoom-controls").bounding_box()
    assert rect["x"] >= canvas["x"], rect
    assert rect["y"] >= canvas["y"], rect
    assert rect["x"] + rect["width"] <= canvas["x"] + canvas["width"], rect
    assert rect["y"] + rect["height"] <= controls["y"], rect


def assert_centered(page, element):
    wait_for_navigation(page)
    rect = element.bounding_box()
    canvas = page.locator("#canvas").bounding_box()
    controls_top = page.locator(".canvas-bottom > *").evaluate_all(
        "els => Math.min(...els.filter(el => el.getClientRects().length).map(el => el.getBoundingClientRect().top))"
    )
    assert abs(rect["x"] + rect["width"] / 2 - (canvas["x"] + canvas["width"] / 2)) < 1
    assert abs(rect["y"] + rect["height"] / 2 - (canvas["y"] + controls_top) / 2) < 1
