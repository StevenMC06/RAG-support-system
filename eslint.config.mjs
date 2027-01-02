import js from "@eslint/js";
import { defineConfig, globalIgnores } from "eslint/config";
import globals from "globals";

export default defineConfig([
  js.configs.recommended,
  {
    files: ["backend/rag_backend/static/**/*.js"],
    languageOptions: {
      sourceType: "script",
      globals: { ...globals.browser, htmx: "readonly" },
    },
  },
  {
    files: ["backend/rag_backend/static/answers.js"],
    languageOptions: { globals: { showMessage: "readonly" } },
  },
  {
    files: ["**/*.mjs"],
    languageOptions: { globals: globals.node },
  },
  globalIgnores([
    "backend/.venv/**",
    "backend/rag_backend/static/htmx.min.js",
  ]),
]);
