import json

from playwright.sync_api import expect


def defer_workspace_import(page, state):
    """Pause a real import after reading the file, before the app receives it."""
    page.evaluate("""() => {
      const read = File.prototype.text;
      File.prototype.text = async function() {
        File.prototype.text = read;
        const text = await read.call(this);
        return new Promise(resolve => {
          window.finishWorkspaceRead = () => resolve(text);
        });
      };
    }""")
    page.locator("#import-file").set_input_files(
        {
            "name": "delayed-workspace.json",
            "mimeType": "application/json",
            "buffer": json.dumps(state).encode(),
        }
    )
    page.wait_for_function("typeof window.finishWorkspaceRead === 'function'")


def finish_workspace_import(page):
    page.evaluate("""() => {
      window.finishWorkspaceRead();
      delete window.finishWorkspaceRead;
    }""")
    # The input is cleared in both success and error paths after processing.
    expect(page.locator("#import-file")).to_have_value("")


def clear_during_expansion(page):
    """Pause ongoing card construction while the user clears the canvas."""
    page.evaluate("""() => {
      const scheduler = window.scheduler, original = scheduler.yield;
      let first = true;
      scheduler.yield = () => {
        if (first) { first = false; return Promise.resolve(); }
        return new Promise(resolve => { window.resumeExpansion = resolve; });
      };
      window.restoreYield = () => { scheduler.yield = original; };
      document.querySelector("#expand-all").click();
    }""")
    try:
        page.wait_for_function("typeof window.resumeExpansion === 'function'")
        # Prepared copies must stay out of both keyboard and accessibility navigation.
        expect(page.locator("#nodes").get_by_role("heading")).to_have_count(1)
        # Tabbing past the last control in the published card leaves the canvas.
        page.locator("#nodes [data-node] .node-footer button").last.focus()
        page.keyboard.press("Tab")
        assert page.evaluate("!document.activeElement.closest('#nodes')")
        page.locator("#clear-canvas").click()
    finally:
        page.evaluate("""async () => {
          // Drain even a stale job, so a late commit is observable.
          scheduler.yield = () => Promise.resolve();
          window.resumeExpansion?.();
          await new Promise(resolve => setTimeout(resolve, 0));
          window.restoreYield();
          delete window.resumeExpansion;
          delete window.restoreYield;
        }""")


def wait_for_navigation(page):
    expect(page.locator("#canvas")).not_to_have_attribute("data-navigating", "true")


def preview_field(page, row):
    wait_for_navigation(page)
    row.locator(".field-expand").hover()
    preview = page.locator("#field-preview")
    expect(preview).to_be_visible()
    expect(row).to_have_attribute("aria-describedby", "field-preview")
    return preview


def page_through_preview(page, last_row):
    # Check the last row and scroll position together. A scroll event can append
    # the last batch between separate reads and move the bottom of the table.
    while True:
        top, height, at_end = last_row.evaluate_all(
            """rows => {
              const el = document.querySelector("#field-preview");
              const atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 1;
              return [el.scrollTop, el.scrollHeight, rows.length > 0 && atBottom];
            }"""
        )
        if at_end:
            return
        page.keyboard.press("PageDown")
        page.wait_for_function(
            """([top, height]) => {
              const el = document.querySelector("#field-preview");
              return el.scrollTop > top || el.scrollHeight > height;
            }""",
            arg=[top, height],
        )


def leave_field_preview(page):
    page.mouse.move(1, 1)
    expect(page.locator("#field-preview")).to_be_hidden()


def set_zoom(page, percent):
    page.locator("#zoom-slider").evaluate(
        "(el, value) => { el.value = value; el.dispatchEvent(new Event('input')); }",
        str(percent),
    )


def wait_for_canvas_frame(page):
    # A wheel event queues the view paint; observe the following frame as well.
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )


def wait_for_canvas_updates(page):
    # Allow card ResizeObserver delivery and its queued edge/layout work to run
    # before checking the asynchronous workers and any resulting navigation.
    wait_for_canvas_frame(page)
    expect(page.locator("#canvas")).to_have_attribute(
        "aria-busy", "false", timeout=30000
    )
    expect(page.locator("#edges")).not_to_have_attribute("aria-busy", "true")
    wait_for_navigation(page)
    wait_for_canvas_frame(page)


def defer_next_layout(page):
    """Hold one real layout request until filtering has superseded it."""
    page.evaluate("""() => {
      const send = Worker.prototype.postMessage;
      Worker.prototype.postMessage = function(...args) {
        if (args[0]?.cmd !== 'layout') return send.apply(this, args);
        Worker.prototype.postMessage = send;
        window.releaseLayoutRequest = () => send.apply(this, args);
      };
    }""")
    page.locator("#arrange").click()
    page.wait_for_function("typeof window.releaseLayoutRequest === 'function'")


def finish_deferred_layout(page):
    page.evaluate("""() => {
      window.releaseLayoutRequest();
      delete window.releaseLayoutRequest;
    }""")
    wait_for_canvas_updates(page)


def pinch_canvas(page, x, y, scale):
    session = page.context.new_cdp_session(page)
    try:
        session.send(
            "Input.synthesizePinchGesture",
            {
                "x": x,
                "y": y,
                "scaleFactor": scale,
                "gestureSourceType": "mouse",
                "relativeSpeed": 800,
            },
        )
    finally:
        session.detach()
    wait_for_canvas_frame(page)


def wheel_canvas(page, x, y, delta_y):
    page.mouse.move(x, y)
    world = page.locator("#world")
    before = world.get_attribute("style")
    page.mouse.wheel(0, delta_y)
    expect(world).not_to_have_attribute("style", before)
    wait_for_canvas_frame(page)


def wheel_events(page, events, *, per_frame=False, slider_after=None):
    """Deliver ordered samples in a burst, or allow each sample to paint."""
    return page.evaluate(
        """async ({events, perFrame, sliderAfter}) => {
          const canvas = document.querySelector('#canvas');
          const paint = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          for (const event of events) {
            canvas.dispatchEvent(new WheelEvent('wheel', {bubbles: true, cancelable: true, ...event}));
            if (perFrame) await paint();
          }
          if (sliderAfter !== null) {
            const slider = document.querySelector('#zoom-slider');
            slider.value = String(sliderAfter);
            slider.dispatchEvent(new Event('input'));
          }
          const immediate = document.querySelector('#world').style.transform;
          await paint();
          return immediate;
        }""",
        {"events": events, "perFrame": per_frame, "sliderAfter": slider_after},
    )


def edge_point(edge):
    point = edge.evaluate("""edge => {
      const path = edge.querySelector('.edge-hit');
      const matrix = path.getScreenCTM(), length = path.getTotalLength();
      const canvas = document.querySelector('#canvas').getBoundingClientRect();
      for (let i = 1; i < 40; i++) {
        const p = path.getPointAtLength(length * i / 40).matrixTransform(matrix);
        if (p.x > canvas.left + 10 && p.x < canvas.right - 10 &&
            p.y > canvas.top + 10 && p.y < canvas.bottom - 100 &&
            document.elementFromPoint(p.x, p.y)?.closest('.edge') === edge)
          return {x: p.x, y: p.y};
      }
    }""")
    assert point, "Connection must have an exposed, clickable segment"
    return point


def open_edge(page, edge):
    wait_for_navigation(page)
    point = edge_point(edge)
    page.mouse.click(point["x"], point["y"])
    expect(page.locator("#edge-navigation")).to_be_visible()


def open_menu(page):
    if not page.locator(".menu-items").is_visible():
        page.locator("#workspace-menu summary").click()


def menu_action(page, selector):
    open_menu(page)
    page.locator(selector).click()


def choose_theme(page, theme):
    open_menu(page)
    page.locator("#theme").select_option(theme)
    page.locator("#workspace-menu summary").click()


def select_middle_index_type(page):
    index = page.locator("#types")
    index.evaluate("el => { el.scrollTop = el.scrollHeight / 2; }")
    # Hit-test the scroll viewport so a missing page cannot be masked by a
    # locator scrolling to a different row elsewhere in the list.
    name = page.wait_for_function(
        """() => {
          const {x, y, width, height} = document.querySelector("#types").getBoundingClientRect();
          return document.elementFromPoint(x + width / 2, y + height / 2)
            ?.closest("#types [data-type]")?.title;
        }"""
    ).json_value()
    index.get_by_title(name, exact=True).click()
    return name


def select_dataset(page, id_):
    page.locator("#dataset").select_option(id_)
    # Selection changes before the fetch completes; restoration records the
    # active dataset only after its snapshot has loaded.
    page.wait_for_function(
        "id => localStorage.getItem('struct-explorer-dataset') === id", arg=id_
    )


def defer_dataset_json(page, id_, suffix):
    """Hold a fetched JSON body while the user selects another dataset."""
    page.evaluate(
        """suffix => {
      const fetch = window.fetch;
      window.fetch = async (...args) => {
        const response = await fetch(...args);
        if (!String(args[0]).endsWith(suffix)) return response;
        window.fetch = fetch;
        const body = await response.json();
        response.json = () => new Promise(resolve => {
          window.finishDatasetRead = () => resolve(body);
        });
        return response;
      };
    }""",
        suffix,
    )
    page.locator("#dataset").select_option(id_)
    page.wait_for_function("typeof window.finishDatasetRead === 'function'")


def finish_dataset_json(page):
    page.evaluate("""async () => {
      window.finishDatasetRead();
      delete window.finishDatasetRead;
      // The body is already fetched; drain its promise continuations before checking state.
      await new Promise(resolve => setTimeout(resolve, 0));
    }""")


def wait_saved(page):
    wait_for_navigation(page)
    expect(page.locator("#save-status")).to_have_text("Saved")


def wait_for_panels(page):
    # Responsive panels settle on the next frame. Do not mistake a panel that
    # is about to close for one that is ready for interaction.
    page.wait_for_function("""() => {
      const index = document.querySelector('#type-panel');
      const inspector = document.querySelector('#inspector-panel');
      return getComputedStyle(index).position !== 'absolute' || index.hidden || inspector.hidden;
    }""")


def open_index(page):
    wait_for_panels(page)
    if not page.locator("#type-panel").is_visible():
        page.locator("#toggle-index").click()


def open_inspector(page):
    wait_for_panels(page)
    if not page.locator("#inspector-panel").is_visible():
        page.locator("#toggle-inspector").click()


def open_type(page, name):
    expect(page.locator("#dataset")).to_be_enabled()
    open_index(page)
    search = page.locator("#search")
    previous = search.input_value()
    search.fill(name)
    page.locator("#types").get_by_title(name, exact=True).click()
    wait_for_navigation(page)
    if search.is_visible():
        search.fill(previous)


def open_document_graph(page):
    """Open the two-card fixture explicitly through the type index and field."""
    open_type(page, "document_t")
    page.locator(".field-row").filter(
        has=page.get_by_text("management_fields", exact=True)
    ).click()
    wait_for_navigation(page)
    open_type(page, "document_t")
    expect(page.locator(".struct-node")).to_have_count(2)
