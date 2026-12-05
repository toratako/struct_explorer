import { fileURLToPath } from "node:url";
import { build, defineConfig, normalizePath } from "vite";

export default defineConfig({
  // Keep the generated site usable under a subdirectory as well as at /.
  base: "./",
  plugins: [
    {
      name: "development-licenses",
      apply: "serve",
      configureServer(server) {
        server.middlewares.use(async (request, response, next) => {
          if (
            request.url?.split("?")[0] !== `${server.config.base}licenses.txt`
          )
            return next();
          try {
            // Reuse Vite's bundled-dependency collection without writing dist/.
            const result = await build({
              root: server.config.root,
              configFile: server.config.configFile,
              mode: server.config.mode,
              logLevel: "silent",
              build: { write: false, watch: null },
            });
            const outputs = Array.isArray(result) ? result : [result];
            const license = outputs
              .flatMap((output) => ("output" in output ? output.output : []))
              .find(
                (file) =>
                  file.type === "asset" && file.fileName === "licenses.txt",
              );
            if (!license || license.type !== "asset")
              throw new Error("Vite did not generate dependency licenses.");
            response.setHeader("Content-Type", "text/plain; charset=utf-8");
            response.setHeader("Cache-Control", "no-store");
            response.end(license.source);
          } catch (error) {
            next(error);
          }
        });
      },
    },
  ],
  // This workspace may also contain large source checkouts and generated docs.
  optimizeDeps: { entries: ["index.html"] },
  server: {
    host: "127.0.0.1",
    port: 8000,
    strictPort: true,
    watch: {
      ignored: [
        normalizePath(fileURLToPath(new URL("./tmp/**", import.meta.url))),
        "**/.venv/**",
        "**/test-results/**",
      ],
    },
  },
  preview: { host: "127.0.0.1", port: 4173, strictPort: true },
  worker: {
    format: "es",
    rolldownOptions: {
      output: { postBanner: "/* Dependency licenses: ../licenses.txt */" },
    },
  },
  build: {
    license: { fileName: "licenses.txt" },
    rolldownOptions: {
      output: { postBanner: "/* Dependency licenses: ../licenses.txt */" },
    },
  },
});
