import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import fs from "node:fs/promises";
import path from "node:path";
import { z } from "zod";
import { config } from "../config.js";
import { detectAdapters, installTools, toolManifest, type AdapterId } from "../adapters/registry.js";
import { ok } from "../core/evidence.js";
import { execFile } from "../core/exec.js";
import { registerTool } from "./helpers.js";
import { VERSION } from "../version.js";

async function skillsRoot(): Promise<string> {
  const candidates = [
    path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")), "../../..", "skills"),
    path.resolve(process.cwd(), "skills")
  ];
  for (const candidate of candidates) {
    try {
      await fs.stat(candidate);
      return candidate;
    } catch {
      continue;
    }
  }
  return candidates[0] ?? path.resolve(process.cwd(), "skills");
}

export function registerSystemTools(server: McpServer): void {
  registerTool(
    server,
    "retrace_probe",
    "Diagnose the Retrace installation: Node version, workspace roots, write policy, external analyzer availability (Capstone, binutils, radare2, Ghidra, PS2 toolchain, emulators) and the number of registered tools. Run this first in any session.",
    { refresh: z.boolean().optional().describe("Bypass the adapter cache") },
    async ({ refresh }) => {
      const adapters = await detectAdapters(refresh === true);
      const roots: Array<{ root: string; exists: boolean; writable: boolean }> = [];
      for (const root of config.workspaceRoots) {
        let exists = false;
        try { await fs.access(root); exists = true; } catch { exists = false; }
        let writable = false;
        if (exists) {
          try { await fs.access(root, fs.constants.W_OK); writable = true; } catch { writable = false; }
        }
        roots.push({ root, exists, writable });
      }
      const git = await execFile("git", ["--version"], { timeoutMs: 8000 }).catch(() => null);
      const missing = adapters.filter((a) => !a.available).map((a) => ({ id: a.id, purpose: a.purpose, install: a.install ?? null }));
      return ok({
        version: VERSION,
        node: process.version,
        platform: `${process.platform}/${process.arch}`,
        transport: config.http ? `stdio + http://${config.http.host}:${config.http.port}${config.http.path}` : "stdio",
        workspaceRoots: roots,
        writeEnabled: config.allowWrite,
        dataDir: config.dataDir,
        limits: { maxFileBytes: config.maxFileBytes, maxScanFiles: config.maxScanFiles, commandTimeoutMs: config.commandTimeoutMs },
        git: git?.code === 0 ? git.stdout.trim() : "unavailable",
        adapters,
        missingTools: missing,
        installHint: missing.length > 0
          ? "Faltan herramientas. Usa retrace_install_tools con confirm=true para instalar automaticamente las posibles, o revisa el comando install de cada una."
          : "Todas las herramientas detectadas estan disponibles.",
        skillsDir: await skillsRoot(),
        ready: roots.some((root) => root.exists)
      });
    }
  );

  registerTool(
    server,
    "retrace_install_tools",
    "Muestra o ejecuta la instalacion automatica de herramientas externas faltantes (capstone, binutils, radare2, ghidra, etc.). Con confirm=false solo muestra plan; con confirm=true ejecuta instaladores automaticos disponibles.",
    {
      tools: z.array(z.string()).optional().describe("IDs de herramientas a instalar. Vacio = todas las faltantes detectadas."),
      confirm: z.boolean().optional().describe("true para ejecutar instalacion automatica. false/omitido = solo plan.")
    },
    async ({ tools, confirm }) => {
      const adapters = await detectAdapters(true);
      const PORTING_PRESET = ["python","capstone","git","make","cmake","objcopy","readelf","objdump","radare2","ghidra","ps2-gcc","ps2-objdump","pcsx2","spimdisasm","m2c"] as AdapterId[];
      let wantedRaw = (tools && tools.length > 0 ? tools : adapters.filter((a) => !a.available).map((a) => a.id)) as string[];
      if (wantedRaw.includes("porting") || wantedRaw.includes("n64-to-ps2")) {
        wantedRaw = [...new Set([...wantedRaw.filter(x=>x!=="porting" && x!=="n64-to-ps2"), ...PORTING_PRESET])];
      }
      const wanted = wantedRaw as AdapterId[];
      const plan = toolManifest().tools.filter((t) => wanted.includes(t.id as AdapterId));
      const cap = wanted.includes("capstone" as AdapterId) ? [{ id: "capstone", command: config.pythonBin, purpose: "Capstone decoder", install: { kind: "python", command: `${config.pythonBin} -m pip install --upgrade capstone` } }] : [];
      const fullPlan = [...plan, ...cap];
      if (!confirm) {
        return ok({
          action: "plan",
          message: "Cartel de instalacion: estas herramientas faltan o fueron solicitadas. Confirma para instalar automaticamente las que tengan instalador.",
          confirmHow: "Vuelve a llamar retrace_install_tools con confirm=true",
          cli: "npx @anthoo582/retrace-mcp install-tools",
          plan: fullPlan,
          localToolDirs: toolManifest().localToolDirs,
          note: "Tambien puedes colocar binarios manualmente en tools/bin dentro del repo; Retrace los detecta primero."
        });
      }
      const result = await installTools(wanted, true);
      const after = await detectAdapters(true);
      return ok({
        action: "install",
        requested: wanted,
        result,
        adaptersAfter: after.map((a) => ({ id: a.id, available: a.available, version: a.version ?? null, source: a.source ?? null }))
      });
    }
  );

  registerTool(
    server,
    "retrace_skill_list",
    "List the bundled engineering skills (hardware, reverse engineering, graphics, audio, build/validation) with their purpose and path.",
    {},
    async () => {
      const root = await skillsRoot();
      let entries: string[] = [];
      try {
        entries = await fs.readdir(root, { withFileTypes: true }).then((list) =>
          list.filter((entry) => entry.isDirectory()).map((entry) => entry.name)
        );
      } catch {
        return ok({ skills: [], warning: `Skills directory not found: ${root}` });
      }
      const skills: Array<{ name: string; title: string; purpose: string; path: string }> = [];
      for (const entry of entries) {
        const file = path.join(root, entry, "SKILL.md");
        try {
          const text = await fs.readFile(file, "utf8");
          const title = /^#\s+(.+)$/m.exec(text)?.[1] ?? entry;
          const purpose = /^purpose:\s*(.+)$/im.exec(text)?.[1] ?? "";
          skills.push({ name: entry, title, purpose, path: file });
        } catch {
          continue;
        }
      }
      return ok({ skills });
    }
  );

  registerTool(
    server,
    "retrace_skill_read",
    "Read the full instructions of one bundled skill before performing the matching engineering task.",
    { name: z.string().describe("Skill directory name, e.g. mips-r5900-engineering") },
    async ({ name }) => {
      if (!/^[a-z0-9-]+$/.test(name)) throw new Error("Invalid skill name");
      const root = await skillsRoot();
      const text = await fs.readFile(path.join(root, name, "SKILL.md"), "utf8");
      return ok({ name, path: path.join(root, name, "SKILL.md"), content: text });
    }
  );

  registerTool(
    server,
    "retrace_limits",
    "Show the active safety limits and the level classification of an operation before doing anything destructive.",
    {},
    async () =>
      ok({
        levels: {
          1: "read: inspect files, binaries, dumps, configs, logs",
          2: "generate: reports, pseudocode, diffs, indexes in .retrace/",
          3: "modify: source, symbols, decomp configs, assets (requires apply=true and write policy)",
          4: "destructive: delete, overwrite ROMs/ELFs, rewrite history (never automated)"
        },
        writeEnabled: config.allowWrite,
        workspaceRoots: config.workspaceRoots,
        legal: "Usa Retrace solo con ROMs/ISOs/dumps/binarios que poseas legalmente y tengas derecho a analizar. No incluye assets de juegos.",
        note: "Level 4 operations are intentionally not exposed as MCP tools."
      })
  );
}

