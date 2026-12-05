import { spawn } from "node:child_process";
import { once } from "node:events";
import { readdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { createServer, preview } from "vite";

const root = fileURLToPath(new URL("../../", import.meta.url));
const {
  values: { dev },
} = parseArgs({
  options: { dev: { type: "boolean", default: false } },
});
// Each run owns its server and chooses a free port; no existing server is reused.
const http = { host: "127.0.0.1", port: 0, strictPort: false, open: false };
const server = dev
  ? await createServer({ root, server: http, optimizeDeps: { force: true } })
  : await preview({ root, base: "/struct-exp/", preview: http });
try {
  if ("listen" in server) await server.listen();
  const address = server.httpServer?.address();
  if (!address || typeof address === "string")
    throw new Error("Preview did not listen");
  const url = `http://127.0.0.1:${address.port}${dev ? "/" : "/struct-exp/"}`;
  const chromium = process.env.CHROMIUM
    ? ["--chromium", process.env.CHROMIUM]
    : [];
  const env = {
    ...process.env,
    TEST_RESULTS_DIR:
      process.env.TEST_RESULTS_DIR ??
      `test-results/${dev ? "development" : "production"}`,
  };
  const plugins = await readdir(new URL("../../plugins/", import.meta.url), {
    withFileTypes: true,
  });
  const suites = [
    { path: "tests/browser", module: "tests.browser" },
    ...plugins
      .filter((entry) => entry.isDirectory())
      .map((entry) => ({
        path: `plugins/${entry.name}/tests/browser`,
        module: `plugins.${entry.name}.tests.browser`,
      })),
  ];
  const scenarios = (
    await Promise.all(
      suites.map(async (suite) => {
        const files = await readdir(
          new URL(`../../${suite.path}/`, import.meta.url),
        ).catch((error) => {
          if (error.code === "ENOENT" && suite.module !== "tests.browser")
            return [];
          throw error;
        });
        return files
          .filter((file) => /^(?!__|test_).*\.py$/.test(file))
          .filter(
            (file) =>
              !dev ||
              suite.module !== "tests.browser" ||
              ["smoke.py", "highlight.py", "layouts.py"].includes(file),
          )
          .map((file) => `${suite.module}.${file.slice(0, -3)}`);
      }),
    )
  )
    .flat()
    .sort();
  for (const module of scenarios) {
    console.log(`\n${module}`);
    const child = spawn("python", ["-m", module, "--url", url, ...chromium], {
      cwd: root,
      stdio: "inherit",
      env,
    });
    const interrupt = () => child.kill("SIGTERM");
    process.once("SIGINT", interrupt);
    process.once("SIGTERM", interrupt);
    try {
      const [code, signal] = await once(child, "close");
      if (code !== 0)
        throw new Error(
          `Browser scenario failed (${signal ?? code}): ${module}`,
        );
    } finally {
      process.off("SIGINT", interrupt);
      process.off("SIGTERM", interrupt);
    }
  }
} finally {
  await server.close();
}
