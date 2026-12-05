import js from "@eslint/js";
import { defineConfig } from "eslint/config";
import globals from "globals";
import tseslint from "typescript-eslint";

export default defineConfig(
  {
    ignores: ["dist/**", "public/**", "tmp/**"],
  },
  {
    files: ["**/*.{ts,mjs}"],
    extends: [js.configs.recommended],
  },
  {
    files: ["**/*.ts"],
    extends: [tseslint.configs.recommended],
  },
  {
    files: ["src/**/*.ts", "plugins/**/*.ts"],
    languageOptions: { globals: globals.browser },
  },
  {
    files: ["**/*.mjs", "vite.config.ts"],
    languageOptions: { globals: globals.node },
  },
);
