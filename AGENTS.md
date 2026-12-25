# Development guidance

Keep usage, distribution, and data-generation instructions in [README](README.md), with specialized procedures in linked documents. Keep implementation navigation and agent guidance here.

## Code and test entry points

Search `src/`, `plugins/`, `tools/`, and `tests/` first. `public/data/` contains large generated datasets; read only the files needed for the task.

Unit tests generally mirror source directories under `tests/web/`. Browser scenarios below are in [tests/browser/](tests/browser/).

| Task                                      | Implementation                                                                                                                       | Browser scenarios or other tests                                                                                 |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------- |
| Startup and types                         | [src/app.ts](src/app.ts), [src/types.ts](src/types.ts)                                                                               | `datasets.py`, `smoke.py`                                                                                        |
| Cards, edges, viewport, selection         | [src/canvas/](src/canvas/)                                                                                                           | `canvas.py`, `opening.py`, `dragging.py`, `stacking.py`                                                          |
| Arrangement, undo, ELK Worker             | [src/canvas/layout/](src/canvas/layout/)                                                                                             | `layouts.py`                                                                                                     |
| Edge routes                               | [src/canvas/routing/](src/canvas/routing/)                                                                                           | `canvas.py`                                                                                                      |
| Type search and incoming references       | [src/catalog/](src/catalog/), [search Worker/client](src/catalog/search/)                                                            | `search.py`, `type_references.py`                                                                                |
| Details and field interactions            | [src/inspector/](src/inspector/)                                                                                                     | `workspace.py`, `exploration.py`, `fields.py`                                                                    |
| Source loading and highlighting           | [src/source/](src/source/)                                                                                                           | `highlight.py`                                                                                                   |
| Persistence, restoration, file IO         | [src/workspace/](src/workspace/)                                                                                                     | `smoke.py`, `workspace.py`                                                                                       |
| Panels, themes, page structure            | [src/ui/](src/ui/), [src/styles/](src/styles/), [index.html](index.html)                                                             | `themes.py`, `accessibility.py`                                                                                  |
| C/C++ extraction                          | [tools/indexer/](tools/indexer/): `cli.py`, `config.py`, `pipeline.py`, `declarations.py`, `build.py`, `snapshot.py`                 | [tests/indexer/](tests/indexer/)                                                                                 |
| TDX ABI                                   | [plugins/tdx/](plugins/tdx/)                                                                                                         | [plugins/tdx/tests/](plugins/tdx/tests/)                                                                         |
| Container annotations and embedding paths | [annotations.py](tools/indexer/annotations.py), [relations.ts](src/inspector/relations.ts), [embedding.ts](src/catalog/embedding.ts) | [test_annotations.py](tests/indexer/test_annotations.py), catalog/canvas unit tests, `relations.py`, `fields.py` |

## Ownership and invariants

- Canvas [cards/](src/canvas/cards/) owns content, measurement, and previews; `cards/render.ts` owns transient filtering and paging. [edges/](src/canvas/edges/) owns connections and endpoint navigation; [viewport/](src/canvas/viewport/) owns pan, zoom, animation, and level of detail. [gesture.ts](src/canvas/gesture.ts) owns the pointer from press to release and the clicks that follow. [view.ts](src/canvas/view.ts) connects them to graph actions and selection.
- Related transient state is one union or object per module (`Engine` in the search client, `RemoteRouter`, `LayoutRun`, `Gesture`, `Preview`, `Session` in `app.ts`). Extend that value instead of adding a flag beside it.
- Register plugins in [plugins/index.ts](plugins/index.ts) and [plugins/indexer.py](plugins/indexer.py). Keep target-specific formats, matching, styles, and tests in the plugin. The inspector owns tab state and keyboard navigation through [InspectorTab](src/inspector/extensions.ts); snapshot writing only stores plugin JSON and dataset-relative paths.
- Container annotations are a core feature; target facts and source evidence live in `plugins/<target>/annotations.json`. Annotations never replace `Field.target`. Embedding paths follow declared by-value fields only. Navigation must reveal fields hidden by filters or pagination.
- Plugin tests use `plugins/<target>/tests/web/*.test.mjs`, `test_*.py`, and `browser/*.py`. Keep browser helpers in `tests/browser/support/`. Python test directories need `__init__.py` for discovery; aggregate runners include core and plugin tests. Core tests cover generic persistence and plugin failures; target formats and host integration belong in plugin tests.

## Test decisions

Keep tests that detect concrete defects in data integrity, search/extraction/layout, persistence, stale asynchronous results, interaction, rendering, or accessibility.

- Assert application outcomes, not copied implementation logic or fixture/mock setup. Mocks may reproduce failures or races. Do not freeze palettes, decorative wording, fixed pixel values, or DOM/cache reuse strategies. Preserve contract checks such as C memory layouts and saved formats; for rendering, check overlap, visibility, and readability.
- Use unit tests for search conditions, formats, layout calculations, and extraction. Use browser tests for interaction/state integration and rendered output. Avoid detecting the same defect at multiple layers or re-testing dependencies.
- Wording, menu placement, and documentation changes do not need new tests. If a small change forces many expectation updates, inspect coupling before updating them. Adjust existing interaction paths as needed.
- Centralize browser interactions and waits in [actions.py](tests/browser/support/actions.py). Wait for actual asynchronous completion, not display-only hashes or wording. Use [generated fixtures](tests/fixtures/) rather than bundled TDX names/counts; validate bundled data in [data.test.mjs](tests/web/workspace/data.test.mjs).
- Keep failure diagnostics and meaningful rendered comparisons, not unexamined success screenshots or measurement-only tests. During cleanup, preserve failure detection; when its value is unclear, inject a defect in a temporary copy to assess it.

## Validation

Start with affected checks; broaden for failures or shared-infrastructure changes. Documentation-only changes need link, formatting, and diff checks. Standard commands and environment setup are in [README](README.md#開発と検証); runners are in [tools/test/](tools/test/), [package.json](package.json), and [CI](.github/workflows/ci.yml).

| Targeted check                                      | Command                                                      |
| --------------------------------------------------- | ------------------------------------------------------------ |
| One JS/TS unit test                                 | `node --import tsx --test tests/web/canvas/history.test.mjs` |
| One browser scenario, with the dev server running   | `python -m tests.browser.search --url http://127.0.0.1:8000` |
| Browser suite using a build matching current source | `npm run test:e2e:built`                                     |

Format only affected files for small edits. Do not rerun passing checks without a new change or unresolved concern.
