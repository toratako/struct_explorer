import type { GetJSON } from "../src/types.ts";
import type { InspectorTab } from "../src/inspector/extensions.ts";
import { errorMessage } from "../src/ui/dom.ts";

const loaders: Record<
  string,
  { label: string; load: (url: URL, getJSON: GetJSON) => Promise<InspectorTab> }
> = {};

// Only registered code can run. Manifest values are data URLs, relative to index.json.
export async function loadInspectorTabs(
  plugins: Record<string, string> = {},
  datasetUrl: URL,
  getJSON: GetJSON,
) {
  const results = await Promise.all(
    Object.entries(plugins).map(async ([id, path]) => {
      const loader = Object.hasOwn(loaders, id) ? loaders[id] : undefined;
      try {
        if (!loader) throw new Error(`Unknown dataset extension: ${id}`);
        return { tab: await loader.load(new URL(path, datasetUrl), getJSON) };
      } catch (error) {
        return {
          error: `Could not load ${loader?.label ?? id}. ${errorMessage(error)}`,
        };
      }
    }),
  );
  return {
    tabs: results.flatMap((result) => (result.tab ? [result.tab] : [])),
    errors: results.flatMap((result) => (result.error ? [result.error] : [])),
  };
}
