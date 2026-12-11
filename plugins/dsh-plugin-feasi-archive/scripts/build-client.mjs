#!/usr/bin/env node
/**
 * Zero-dependency deterministic client bundle assembler for `dsh-plugin-feasi-archive`.
 * Injects modular P3 component files (`client-admin-p0.js`, `client-deduct.js`, `client-writing.js`)
 * and `client-v05.css` into the single-entry `window.__ModuleLoader__.load` bundle `lib/client.js`,
 * then verifies JS syntax with `node --check`.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const libDir = join(root, "lib");

const clientPath = join(libDir, "client.js");
let clientSrc = readFileSync(clientPath, "utf8");

const components = [
  readFileSync(join(libDir, "client-admin-p0.js"), "utf8"),
  readFileSync(join(libDir, "client-deduct.js"), "utf8"),
  readFileSync(join(libDir, "client-writing.js"), "utf8"),
].join("\n\n");

const css = readFileSync(join(libDir, "client-v05.css"), "utf8").replace(/`/g, "\\`");

const compRe = /\/\* __P3_COMPONENTS_START__ \*\/[\s\S]*?\/\* __P3_COMPONENTS_END__ \*\//;
const cssRe = /\/\* __P3_CSS_START__ \*\/[\s\S]*?\/\* __P3_CSS_END__ \*\//;

if (!compRe.test(clientSrc) || !cssRe.test(clientSrc)) {
  throw new Error("Missing __P3_COMPONENTS__ or __P3_CSS__ markers in lib/client.js");
}

clientSrc = clientSrc.replace(
  compRe,
  () => `/* __P3_COMPONENTS_START__ */\n${components}\n    /* __P3_COMPONENTS_END__ */`
);
clientSrc = clientSrc.replace(
  cssRe,
  () => `/* __P3_CSS_START__ */\n${css}\n/* __P3_CSS_END__ */`
);

writeFileSync(clientPath, clientSrc, "utf8");
execFileSync(process.execPath, ["--check", clientPath], { stdio: "inherit" });
console.log(`[build-client] assembled lib/client.js (${clientSrc.length} bytes) & syntax verified OK`);
