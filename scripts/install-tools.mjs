#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, "..");
const manifestPath = path.join(repo, "tools", "tool-manifest.json");
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));

const args = new Set(process.argv.slice(2));
const dry = args.has("--dry-run") || args.has("-n");
const only = process.argv.find((a) => a.startsWith("--only="))?.split("=")[1]?.split(",").filter(Boolean);

function hasWinget() {
  if (process.platform !== "win32") return false;
  const r = spawnSync("powershell.exe", ["-NoProfile","-Command","Get-Command winget -ErrorAction SilentlyContinue"], { stdio: "ignore" });
  return r.status === 0;
}
const WINGET = hasWinget();

function run(cmd) {
  console.log(`\n> ${cmd}`);
  if (dry) return { status: 0, dry: true };
  if (process.platform === "win32" && cmd.startsWith("winget ") && !WINGET) {
    console.log("  winget no disponible. Saltando comando winget.");
    return { status: 1, skipped: true };
  }
  const shell = process.platform === "win32" ? "powershell.exe" : "sh";
  const shellArgs = process.platform === "win32" ? ["-NoProfile", "-Command", cmd] : ["-lc", cmd];
  const r = spawnSync(shell, shellArgs, { stdio: "inherit" });
  return r;
}

function platformKey() {
  if (process.platform === "win32") return "windows";
  if (process.platform === "darwin") return "macos";
  return "linux";
}

const py = process.env.RETRACE_PYTHON || "python";
const results = [];

console.log("Retrace tool installer");
console.log(`Repo: ${repo}`);
console.log(`Local bin: ${path.join(repo, "tools", "bin")}`);
console.log(dry ? "Mode: dry-run" : "Mode: install");

const pkgs = (manifest.python?.packages ?? []).map((p) => p.name);
if (pkgs.length > 0 && (!only || only.some((o) => pkgs.includes(o) || o === "python"))) {
  const cmd = `${py} -m pip install --upgrade ${pkgs.join(" ")}`;
  const r = run(cmd);
  results.push({ id: "python-packages", ok: r.status === 0, cmd });
}

for (const tool of manifest.tools ?? []) {
  if (tool.id === "capstone" || tool.id === "pyelftools") continue; // handled above
  if (only && !only.includes(tool.id)) continue;
  const install = tool.install ?? {};
  const cmd = install.all || install[platformKey()] || null;
  if (!cmd) {
    console.log(`\n- ${tool.id}: manual -> ${install.manual ?? "(sin comando automatico)"}`);
    results.push({ id: tool.id, ok: false, manual: install.manual ?? true, cmd: null });
    continue;
  }
  // skip dangerous/system-heavy ones unless explicitly requested
  const heavy = new Set(["ghidra", "ps2dev", "binutils"]);
  if (!only && heavy.has(tool.id)) {
    console.log(`\n- ${tool.id}: omitido (manual/pesado). Ejecuta con --only=${tool.id} si quieres.`);
    results.push({ id: tool.id, ok: false, skipped: true, cmd });
    continue;
  }
  const r = run(cmd);
  results.push({ id: tool.id, ok: r.status === 0, cmd });
}

console.log("\n== Resumen ==");
for (const r of results) {
  const state = r.ok ? "OK" : r.skipped ? "SKIP" : r.manual ? "MANUAL" : "FAIL";
  console.log(`${state}\t${r.id}${r.cmd ? `\t${r.cmd}` : ""}`);
}
console.log("\nSi una herramienta es manual, descarga la ultima release y coloca el binario en tools/bin/.");
