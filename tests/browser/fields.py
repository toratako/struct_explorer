"""Search a large type's fields from its card and the Inspector."""

from playwright.sync_api import expect

from tests.browser.support import browser_session, dataset, open_app, run_cli
from tests.browser.support.actions import (
    choose_theme,
    open_type,
    page_through_preview,
    select_dataset,
    set_zoom,
    wait_for_canvas_updates,
    wait_for_navigation,
)
from tests.browser.support.assertions import contrast_check, contrast_ratio
from tests.browser.support.geometry import assert_in_view, positions


def filter_positions(page, query):
    wait_for_canvas_updates(page)
    return {
        "cards": [(n["id"], n["x"], n["y"]) for n in positions(page)],
        "view": page.locator("#world").get_attribute("style"),
        "input": query.bounding_box(),
    }


def run(url, chromium):
    data = dataset("fixture-v2")
    large = next(r for r in data["records"] if r["name"] == "large_record_t")
    errors = []
    with browser_session(chromium) as browser:
        page = browser.new_page(viewport={"width": 1600, "height": 1200})
        page.on("pageerror", lambda error: errors.append(str(error)))
        open_app(page, url)
        open_type(page, "large_record_t")
        card = page.locator(f'[data-node="{large["id"]}"]')
        rows = card.locator(".field-row")
        expect(rows).to_have_count(10)
        card.locator("[data-next-fields]").click()
        expect(rows).to_have_count(35)
        query = card.get_by_role("searchbox")
        query.fill("value_543")
        expect(rows).to_have_count(1)
        expect(query).to_be_focused()
        expect(rows.locator(".field-name")).to_have_text("value_543")
        expect(rows.locator(".field-name mark")).to_have_text("value_543")
        query.fill("=value_543 unsigned")
        expect(rows).to_have_count(1)
        expect(rows.locator(".field-type mark")).to_have_text("unsigned")
        query.fill("vaule_543")
        expect(rows).to_have_count(0)
        query.fill("=value_543 | =value_2")
        expect(rows.locator(".field-name")).to_have_text(["value_2", "value_543"])
        query.fill("struct shared")
        expect(rows.locator(".field-name")).to_have_text("last_link")
        expect(rows.locator(".field-type mark")).to_have_text(
            ["shared", "struct", "shared"]
        )
        query.fill("=value_543 unsigned")
        for theme in ["workbench", "workbench-black", "dark"]:
            choose_theme(page, theme)
            contrast_check(
                page,
                ".node-field-controls input[type=search], .node-field-controls label, .field-match-count, .memory-search, .field-row mark",
            )
            if theme != "dark":
                # Editable fields must remain distinguishable from their surface.
                for search in [query, page.locator(".memory-search")]:
                    border, background = search.evaluate("""el => {
                      const style = getComputedStyle(el);
                      return [style.borderTopColor, style.backgroundColor];
                    }""")
                    assert contrast_ratio(border, background) >= 3
        query.fill("")
        expect(card.locator("mark")).to_have_count(0)
        card.get_by_role("checkbox", name="Linked only").check()
        expect(rows).to_have_count(1)
        expect(rows.locator(".field-name")).to_have_text("last_link")
        rows.focus()
        page.keyboard.press("Enter")
        expect(page.locator(".edge")).to_have_count(1)

        # Filtering must leave both cards and the viewport in place, including
        # after ResizeObserver delivery and with a worker-backed layout enabled.
        page.locator("#auto-arrange").check()
        for method in ["standard", "network-simplex"]:
            if method != "standard":
                page.locator("#layout-menu summary").click()
                page.locator(f'[name="layout-method"][value="{method}"]').check()
            open_type(page, "large_record_t")
            page.locator('.struct-node[aria-label="shared_t"] .node-select').focus()
            page.keyboard.press("Enter")
            query.focus()
            expect(page.locator(".struct-node.selected")).to_have_attribute(
                "aria-label", "shared_t"
            )
            before = filter_positions(page, query)
            linked = card.get_by_role("checkbox", name="Linked only")
            linked.uncheck()
            expect(rows).to_have_count(26)
            expanded_height = card.bounding_box()["height"]
            assert filter_positions(page, query) == before
            query.fill("value_543")
            expect(rows).to_have_count(1)
            expect(query).to_be_focused()
            expect(page.locator(".edge")).to_have_count(0)
            assert filter_positions(page, query) == before
            assert card.bounding_box()["height"] < expanded_height
            query.fill("missing_field")
            expect(rows).to_have_count(0)
            assert filter_positions(page, query) == before
            query.fill("")
            expect(rows).to_have_count(26)
            assert filter_positions(page, query) == before
            linked.check()
            expect(rows).to_have_count(1)
            expect(page.locator(".edge")).to_have_count(1)
            assert filter_positions(page, query) == before
        page.locator("#auto-arrange").uncheck()

        # A collapsed source keeps its distant connection as an actual row.
        linked.uncheck()
        card.get_by_role("button", name="Show all", exact=True).focus()
        page.keyboard.press("Enter")
        card.get_by_role("button", name="Collapse", exact=True).focus()
        page.keyboard.press("Enter")
        expect(rows).to_have_count(11)
        expect(rows.last.locator(".field-name")).to_have_text("last_link")
        expect(card.locator(".field-match-count")).to_have_text("11 / 545")
        expect(page.locator(".edge")).to_have_count(1)
        open_type(page, "large_record_t")
        wait_for_canvas_updates(page)
        gap = card.get_by_role("separator")
        expect(gap).to_have_count(1)
        gap_box = gap.bounding_box()
        previous_box, last_box = rows.nth(9).bounding_box(), rows.last.bounding_box()
        assert gap_box["y"] >= previous_box["y"] + previous_box["height"] - 1
        assert gap_box["y"] + gap_box["height"] <= last_box["y"] + 1
        assert gap_box["height"] < last_box["height"]
        contrast_check(page, ".field-gap")
        rows.nth(9).focus()
        page.keyboard.press("Tab")
        expect(rows.last).to_be_focused()
        port_y = page.locator(".edge-port").evaluate("""el =>
          new DOMPoint(el.cx.baseVal.value, el.cy.baseVal.value)
            .matrixTransform(el.getScreenCTM()).y""")
        last_box = rows.last.bounding_box()
        assert abs(port_y - last_box["y"] - last_box["height"] / 2) < 4
        card.locator("[data-next-fields]").focus()
        page.keyboard.press("Enter")
        expect(rows).to_have_count(36)
        expect(card.locator(".field-match-count")).to_have_text("36 / 545")

        # Broad searches retain matching connections past the ordinary limit;
        # removing their target must invalidate the source's displayed rows.
        query.fill("l")
        expect(rows).to_have_count(26)
        expect(rows.last.locator(".field-name")).to_have_text("last_link")
        open_type(page, "shared_t")
        page.get_by_role(
            "button", name="Remove shared_t from canvas", exact=True
        ).focus()
        page.keyboard.press("Enter")
        expect(rows).to_have_count(25)
        expect(page.locator(".edge")).to_have_count(0)
        query.fill("last_link")
        rows.focus()
        page.keyboard.press("Enter")
        wait_for_navigation(page)
        query.fill("")
        expect(rows).to_have_count(26)
        linked.check()

        # Global field navigation reveals a row previously excluded by the filter.
        page.locator("#search").fill("value_542")
        page.locator(f'#types [data-type="{large["id"]}"]').click()
        expect(page.locator(".field-row.active .field-name")).to_have_text("value_542")
        expect(card.get_by_role("checkbox", name="Linked only")).not_to_be_checked()

        inspector = page.get_by_role("region", name="Selected type")
        inspector_query = inspector.get_by_role("searchbox", name="Search fields")
        inspector_rows = inspector.locator("button.memory-item:visible")
        inspector_query.press_sequentially("VALUE_543")
        expect(inspector_query).to_be_focused()
        expect(inspector_rows).to_have_count(1)
        expect(inspector_rows).to_contain_text("value_543")
        expect(inspector_rows.locator("mark")).to_have_text("value_543")
        inspector_query.fill("=value_543 unsigned")
        expect(inspector_rows.locator(".memory-field-type mark")).to_have_text(
            "unsigned"
        )
        inspector_query.fill("=value_543 | =value_2")
        expect(inspector_rows.locator("mark")).to_have_text(["value_2", "value_543"])
        inspector_query.fill("vaule_543")
        expect(inspector_rows).to_have_count(0)
        expect(
            inspector.locator(".memory-strip").get_by_role(
                "button", name="value_0", exact=True
            )
        ).to_be_visible()
        inspector_query.fill("missing_field")
        expect(inspector_rows).to_have_count(0)
        expect(inspector.get_by_role("status")).not_to_be_empty()
        inspector_query.fill(" STRUCT SHARED ")
        expect(inspector_rows).to_have_count(1)
        expect(inspector_rows).to_contain_text("last_link")
        expect(inspector_rows.locator(".memory-field-type mark")).to_have_text(
            ["shared", "struct", "shared"]
        )
        contrast_check(page, ".memory-item:not([hidden]) mark")
        # Return from overview to a field near the bottom of a tall card.
        # Changing theme here also changes every intervening row's height.
        set_zoom(page, 35)
        choose_theme(page, "workbench")
        inspector_rows.click()
        assert_in_view(page, rows.last)
        port = page.locator(".edge-port")
        port_y = port.evaluate("""el => new DOMPoint(el.cx.baseVal.value, el.cy.baseVal.value)
            .matrixTransform(el.getScreenCTM()).y""")
        row_box = rows.last.bounding_box()
        assert abs(port_y - row_box["y"] - row_box["height"] / 2) < 4
        expect(
            page.get_by_role("region", name="Selected field").get_by_role(
                "heading", name="last_link"
            )
        ).to_be_visible()
        inspector.get_by_role("tab", name="Field references").click()
        inspector.get_by_role("tab", name="Definition").click()
        expect(inspector_query).to_have_value(" STRUCT SHARED ")
        expect(inspector_rows).to_have_count(1)

        # Session-only filters do not leak to the same type ID in another snapshot.
        select_dataset(page, "fixture-v1")
        open_type(page, "large_record_t")
        expect(card.get_by_role("searchbox")).to_have_value("")
        expect(inspector_query).to_have_value("")
        expect(rows).to_have_count(10)
        # Full expansion and collapse still work alongside pagination.
        card.locator("[data-more]").focus()
        page.keyboard.press("Enter")
        expect(rows).to_have_count(545)
        card.locator("[data-more]").focus()
        page.keyboard.press("Enter")
        expect(rows).to_have_count(10)

        open_type(page, "enum_holder_t")
        holder = page.locator(".struct-node").filter(
            has=page.get_by_role("button", name="enum_holder_t", exact=True)
        )
        holder.locator(".node-select").focus()
        page.keyboard.press("Tab")
        preview = page.locator("#field-preview")
        expect(preview).to_be_visible()
        last_value = preview.get_by_role("rowheader", name="LARGE_VALUE_63", exact=True)
        page_through_preview(page, preview, last_value)
        expect(last_value).to_be_in_viewport()
        page.keyboard.press("Escape")
        page.keyboard.press("Enter")
        enumeration = page.locator(".struct-node.enum")
        names = enumeration.locator(".field-name")
        expect(names.last).to_have_text("LARGE_VALUE_9")
        enumeration.locator("[data-next-fields]").focus()
        page.keyboard.press("Enter")
        expect(names.last).to_have_text("LARGE_VALUE_34")
        enumeration.get_by_role("button", name="Show all").focus()
        page.keyboard.press("Enter")
        expect(names.last).to_have_text("LARGE_VALUE_63")
        page.keyboard.press("Enter")
        expect(names.last).to_have_text("LARGE_VALUE_9")
        assert not errors, errors
    print(
        "Fields passed: card and Inspector search, pagination, search focus, links and dataset isolation."
    )


if __name__ == "__main__":
    run_cli(run, __doc__)
