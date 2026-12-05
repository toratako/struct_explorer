"""Verify real SVG geometry, viewport clipping, and usable canvas area."""

import json
from io import BytesIO

from PIL import Image, ImageChops
from playwright.sync_api import expect

from tests.browser.support import (
    browser_session,
    dataset,
    open_app,
    run_cli,
)
from tests.browser.support.actions import (
    open_document_graph,
    open_edge,
    open_index,
    open_type,
    set_zoom,
    wait_saved,
    wheel_canvas,
)
from tests.browser.support.fixtures import BRANCH_COUNT, CATALOG_EDGES
from tests.browser.support.geometry import assert_in_view


def run(url, chromium):
    data = dataset("fixture-v2")
    by_name = {r["name"]: r for r in data["records"]}
    root, child, blocker = [
        by_name[n] for n in ["document_t", "management_t", "catalog_t"]
    ]
    field = next(f for f in root["fields"] if f["name"] == "management_fields")
    fixture = {
        "schemaVersion": 1,
        "dataset": data["meta"]["id"],
        "commit": data["meta"]["commit"],
        "nodes": [
            {"type": root["id"], "x": 20, "y": 100},
            {"type": child["id"], "x": 1050, "y": 100},
            {"type": blocker["id"], "x": 500, "y": -20},
        ],
        "edges": [{"from": root["id"], "field": field["id"], "to": child["id"]}],
        "zOrder": [root["id"], child["id"], blocker["id"]],
        "selection": {"type": root["id"], "field": field["id"]},
        "view": {"x": 0, "y": 0, "zoom": 1},
        "expanded": [blocker["id"]],
        "showReserved": True,
        "autoArrange": False,
        "layoutMethod": "standard",
    }
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        open_app(page, url)
        open_document_graph(page)
        page.locator("#close-index").click()
        page.locator("#close-inspector").click()

        page.locator("#import-file").set_input_files(
            {
                "name": "routing.json",
                "mimeType": "application/json",
                "buffer": json.dumps(fixture).encode(),
            }
        )
        # The previous graph also has one edge; wait for the imported nodes.
        expect(page.locator(f'.struct-node[data-node="{blocker["id"]}"]')).to_have_css(
            "left", "500px"
        )
        expect(page.locator(".edge")).to_have_count(1)
        # Cards update synchronously; the retained SVG updates on the next frame.
        page.wait_for_function(
            """id => {
          const card = [...document.querySelectorAll('.struct-node')].find(el => el.dataset.node === id);
          return +document.querySelector('.edge .edge-port').getAttribute('cx') === card.offsetLeft + card.offsetWidth;
        }""",
            arg=root["id"],
        )
        # Sample the actual rounded SVG path, not just the router's control points.
        geometry = page.evaluate("""() => {
          const path=document.querySelector('.edge .edge-line'), length=path.getTotalLength();
          const cards=[...document.querySelectorAll('.struct-node')].map(n=>({x:parseFloat(n.style.left),y:parseFloat(n.style.top),w:n.offsetWidth,h:n.offsetHeight}));
          const points=Array.from({length:Math.ceil(length/2)+1},(_,i)=>{const p=path.getPointAtLength(Math.min(length,i*2));return {x:p.x,y:p.y}});
          const collisions=points.filter(p=>cards.some(r=>p.x>r.x+1&&p.x<r.x+r.w-1&&p.y>r.y+1&&p.y<r.y+r.h-1));
          return {collisions,minimumY:Math.min(...points.map(p=>p.y)),length};
        }""")
        assert not geometry["collisions"], geometry
        assert geometry["minimumY"] < 0, geometry

        # A path deliberately routed above the viewport must not paint over the topbar.
        wait_saved(page)
        page.mouse.move(5, 5)
        canvas_top = round(page.locator("#canvas").bounding_box()["y"])
        before = Image.open(BytesIO(page.screenshot()))
        page.locator("#edges").evaluate("el=>el.style.visibility='hidden'")
        after = Image.open(BytesIO(page.screenshot()))
        assert (
            ImageChops.difference(before, after)
            .crop((0, 0, 1440, canvas_top))
            .getbbox()
            is None
        )
        assert (
            ImageChops.difference(before, after)
            .crop((0, canvas_top, 1440, 900))
            .getbbox()
            is not None
        )
        page.locator("#edges").evaluate("el=>el.style.visibility=''")

        # Opening a docked panel resizes the SVG viewport; panning and zooming share one transform.
        open_index(page)
        page.locator("#canvas").focus()
        page.keyboard.press("ArrowRight")
        page.locator("#zoom-slider").focus()
        page.keyboard.press("ArrowLeft")
        page.wait_for_function(
            'document.querySelector("#edges").viewBox.baseVal.width === document.querySelector("#canvas").clientWidth'
        )
        bounds = page.locator("#canvas").bounding_box()
        before = Image.open(BytesIO(page.screenshot()))
        page.locator("#edges").evaluate("el=>el.style.visibility='hidden'")
        after = Image.open(BytesIO(page.screenshot()))
        assert (
            ImageChops.difference(before, after)
            .crop((0, 0, int(bounds["x"]), 900))
            .getbbox()
            is None
        )
        page.locator("#edges").evaluate("el=>el.style.visibility=''")
        page.locator("#close-index").click()

        # Several branches, including two distinct fields entering the same type.
        names = [
            "document_t",
            "management_t",
            "history_t",
            "identifier_t",
        ]
        positions = [(20, 180), (550, 20), (550, 680), (1080, 300)]
        dense = {
            **fixture,
            "nodes": [
                {"type": by_name[name]["id"], "x": x, "y": y}
                for name, (x, y) in zip(names, positions)
            ],
            "zOrder": [by_name[name]["id"] for name in names],
            "edges": [],
            "expanded": [],
            "showReserved": False,
            "view": {"x": 20, "y": 20, "zoom": 0.8},
        }
        for owner, name in [
            ("document_t", "management_fields"),
            ("document_t", "history_fields"),
            ("management_t", "document_id"),
            ("history_t", "history_id"),
        ]:
            record = by_name[owner]
            member = next(f for f in record["fields"] if f["name"] == name)
            dense["edges"].append(
                {"from": record["id"], "field": member["id"], "to": member["target"]}
            )
        page.locator("#import-file").set_input_files(
            {
                "name": "branches.json",
                "mimeType": "application/json",
                "buffer": json.dumps(dense).encode(),
            }
        )
        expect(page.locator(".edge")).to_have_count(4)
        ends = page.locator(".edge").evaluate_all("""edges => edges.map(e => {
          const path=e.querySelector('.edge-line'), p=path.getPointAtLength(path.getTotalLength());
          return {id:e.dataset.to,x:p.x,y:p.y};
        })""")
        shared = [e for e in ends if e["id"] == by_name["identifier_t"]["id"]]
        assert len(shared) == 2 and shared[0]["y"] != shared[1]["y"], shared
        collisions = page.evaluate("""() => {
          const cards=[...document.querySelectorAll('.struct-node')].map(n=>({x:parseFloat(n.style.left),y:parseFloat(n.style.top),w:n.offsetWidth,h:n.offsetHeight}));
          return [...document.querySelectorAll('.edge')].flatMap(e => {
            const path=e.querySelector('.edge-line'), length=path.getTotalLength();
            return Array.from({length:Math.ceil(length/2)},(_,i)=>path.getPointAtLength(i*2)).filter(p=>cards.some(r=>p.x>r.x+1&&p.x<r.x+r.w-1&&p.y>r.y+1&&p.y<r.y+r.h-1)).map(p=>({x:p.x,y:p.y}));
          });
        }""")
        assert not collisions, collisions
        edge = page.locator(".edge").first
        first = edge.locator(".edge-line").first.get_attribute("d")
        header = (
            page.locator(".struct-node").first.locator(".node-header").bounding_box()
        )
        page.mouse.move(header["x"] + 20, header["y"] + 20)
        page.mouse.down()
        page.mouse.move(header["x"] + 20, header["y"] + 70, steps=4)
        page.mouse.up()
        expect(edge.locator(".edge-line").first).not_to_have_attribute("d", first)
        page.locator("#canvas").focus()
        page.keyboard.press("/")
        expect(page.locator("#search")).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.locator("#type-panel")).to_be_hidden()
        # Pan to a distant branch of an expanded graph. The port must still
        # meet its field on the transformed card, also while zooming.
        page.locator("#clear-canvas").click()
        open_type(page, "catalog_t")
        page.locator("#expand-all").click()
        expect(page.locator(".edge")).to_have_count(CATALOG_EDGES)
        branch = f"branch_{BRANCH_COUNT - 1}_t"
        open_type(page, branch)
        edge = page.locator(
            f'.edge[data-source-type-name="{branch}"][data-source-field-name="first"]'
        )
        page.locator("#canvas").focus()
        page.keyboard.press("ArrowRight")
        bounds = page.locator("#canvas").bounding_box()
        wheel_canvas(page, bounds["x"] + bounds["width"] / 2, bounds["y"] + 200, -32)

        def assert_port_meets_row():
            dx, dy = edge.evaluate("""edge => {
              const port = edge.querySelector('.edge-port');
              const p = new DOMPoint(port.cx.baseVal.value, port.cy.baseVal.value)
                .matrixTransform(port.getScreenCTM());
              const row = document.querySelector(
                `[data-owner="${CSS.escape(edge.dataset.from)}"][data-field="${CSS.escape(edge.dataset.field)}"]`
              ).getBoundingClientRect();
              const card = document.querySelector(
                `[data-node="${CSS.escape(edge.dataset.from)}"]`
              ).getBoundingClientRect();
              return [Math.min(Math.abs(p.x - card.left), Math.abs(p.x - card.right)),
                Math.abs(p.y - (row.top + row.bottom) / 2)];
            }""")
            # The field center is measured inside the card's border.
            assert dx < 1 and dy < 4, (dx, dy)

        assert_port_meets_row()
        wait_saved(page)
        assert_port_meets_row()
        # An offscreen port must not stretch the bounds of a clipped connection
        # back to its distant card. Include the whole group, not just its stroke.
        oversized = page.locator(".edge").evaluate_all("""edges => {
          const view = document.querySelector("#canvas").getBoundingClientRect();
          return edges.some(edge => {
            const stroke = edge.querySelector(".edge-line");
            if (!stroke) return false;
            const group = edge.getBoundingClientRect(), line = stroke.getBoundingClientRect();
            return line.left - group.left > view.width || group.right - line.right > view.width ||
              line.top - group.top > view.height || group.bottom - line.bottom > view.height;
          });
        }""")
        assert not oversized, "An offscreen port expanded a clipped connection"
        open_edge(page, edge)
        expect(page.locator("#edge-source-type")).to_have_text(branch)
        page.keyboard.press("Escape")

        # A connection far outside the painted surface still opens from the
        # keyboard and can take the user directly to its source field.
        distant = page.locator(".edge").evaluate_all("""edges => {
          const view = document.querySelector("#canvas").getBoundingClientRect();
          const card = id => document.querySelector(`[data-node="${CSS.escape(id)}"]`)
            .getBoundingClientRect();
          return edges.findIndex(edge => {
            const a = card(edge.dataset.from), b = card(edge.dataset.to);
            return Math.min(a.top,b.top) > view.bottom + view.height * 2 ||
                   Math.max(a.bottom,b.bottom) < view.top - view.height * 2;
          });
        }""")
        assert distant >= 0
        distant_edge = page.locator(".edge").nth(distant)
        owner = distant_edge.get_attribute("data-from")
        field = distant_edge.get_attribute("data-field")
        distant_edge.focus()
        expect(distant_edge).to_be_focused()
        page.keyboard.press("Enter")
        page.locator("#edge-source").click()
        source_row = page.locator(f'[data-owner="{owner}"][data-field="{field}"]')
        expect(source_row).to_be_focused()
        assert_in_view(page, source_row)

        # Overview navigation exposes one title per card even far outside the
        # viewport. Tabbing into a covered field must land on that title.
        set_zoom(page, 35)
        cards = page.locator("#nodes .struct-node")
        far_index = cards.evaluate_all("""cards => {
          const view = document.querySelector("#canvas").getBoundingClientRect();
          return cards.findIndex((card, i) => {
            const r = card.getBoundingClientRect();
            return i > 0 && (r.bottom < view.top - view.height ||
                             r.top > view.bottom + view.height);
          });
        }""")
        assert far_index > 0
        far = cards.nth(far_index)
        before_far = cards.nth(far_index - 1)
        expect(far.get_by_role("button")).to_have_count(1)
        far.locator(".node-overview").focus()
        page.keyboard.press("Shift+Tab")
        expect(before_far.locator(".node-overview")).to_be_focused()
        page.keyboard.press("Tab")
        expect(far.locator(".node-overview")).to_be_focused()
        set_zoom(page, 65)
        expect(far.locator(".node-select")).to_be_focused()
        expect(far.get_by_role("button")).not_to_have_count(1)
        for width, height in [(1366, 768), (1440, 500), (390, 844), (320, 568)]:
            page.set_viewport_size({"width": width, "height": height})
            bounds = page.locator("#canvas").bounding_box()
            assert bounds["width"] > 0 and bounds["height"] > 0
            assert bounds["x"] >= 0 and bounds["y"] >= 0
            assert bounds["x"] + bounds["width"] <= width
            assert bounds["y"] + bounds["height"] <= height
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth && document.documentElement.scrollHeight <= innerHeight"
            )
        assert not errors, errors
    print(
        "Canvas checks passed: rendered SVG avoids cards, viewport clipping, connection updates and resizing."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
