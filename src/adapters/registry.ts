import fs from "node:fs";
import path from "node:path";
import { config } from "../config.js";
import { execFile, firstLine } from "../core/exec.js";

export type AdapterId =
  | "python"
  | "capstone"
  | "readelf"
  | "objdump"
  | "objcopy"
  | "nm"
  | "strings"
  | "radare2"
  | "riscv"
  | "ghidra"
  | "gdb"
  | "pcsx2"
  | "ps2-gcc"
  | "ps2-objdump"
  | "git"
  | "make"
  | "cmake"
  | "ninja"
  | "splat"
  | "n64recomp"
  | "m2c"
  | "asm-differ"
  | "ps2client"
  | "ps2-packer"
  | "mkisofs"
  | "genisoimage"
  | "pine"
  | "spimdisasm"
  | "RSPRecomp"
  | "objdiff"
  | "decomp-permuter"
  | "rizin"
  | "isoinfo"
  | "7z";

export type AdapterStatus = {
  id: AdapterId;
  command: string;
  available: boolean;
  version?: string;
  purpose: string;
  source?: "bundled" | "system";
  install?: InstallHint;
};

export type InstallHint = {
  command: string;
  kind: "python" | "system" | "manual";
  note?: string;
};

type Candidate = { id: AdapterId; command: string; purpose: string; versionArgs: string[]; install: InstallHint };

const PIP = `${config.pythonBin} -m pip install --upgrade`;

const CANDIDATES: Candidate[] = [
  { id: "python", command: config.pythonBin, purpose: "Hosts the Capstone MIPS disassembly bridge", versionArgs: ["--version"], install: { kind: "system", command: "winget install Python.Python.3.12", note: "Instala Python 3.12+ y reinicia terminal." } },
  { id: "readelf", command: "readelf", purpose: "GNU ELF inspection cross-check", versionArgs: ["--version"], install: { kind: "system", command: "winget install MSYS2.MSYS2", note: "Luego instala binutils en MSYS2: pacman -S mingw-w64-ucrt-x86_64-binutils. Alternativa: usa WSL." } },
  { id: "objdump", command: "objdump", purpose: "GNU disassembly cross-check", versionArgs: ["--version"], install: { kind: "system", command: "winget install MSYS2.MSYS2", note: "Luego: pacman -S mingw-w64-ucrt-x86_64-binutils." } },
  { id: "objcopy", command: "objcopy", purpose: "Binary format conversion (N64 ROM byte order)", versionArgs: ["--version"], install: { kind: "system", command: "winget install MSYS2.MSYS2", note: "Luego: pacman -S mingw-w64-ucrt-x86_64-binutils." } },
  { id: "nm", command: "nm", purpose: "Symbol table listing", versionArgs: ["--version"], install: { kind: "system", command: "winget install MSYS2.MSYS2", note: "Luego: pacman -S mingw-w64-ucrt-x86_64-binutils." } },
  { id: "strings", command: "strings", purpose: "ASCII string extraction", versionArgs: ["--version"], install: { kind: "system", command: "winget install MSYS2.MSYS2", note: "Luego: pacman -S mingw-w64-ucrt-x86_64-binutils." } },
  { id: "radare2", command: "r2", purpose: "Deep binary analysis and cross-references", versionArgs: ["-v"], install: { kind: "system", command: "winget install Radare.Radare2", note: "O descarga ultima release: https://github.com/radareorg/radare2/releases" } },
  { id: "ghidra", command: "analyzeHeadless", purpose: "Decompilation via Ghidra headless", versionArgs: ["-help"], install: { kind: "manual", command: "winget install NSA.Ghidra", note: "Requiere JDK. Ultima: https://github.com/NationalSecurityAgency/ghidra/releases" } },
  { id: "gdb", command: "gdb-multiarch", purpose: "Remote MIPS debugging sessions", versionArgs: ["--version"], install: { kind: "system", command: "winget install MSYS2.MSYS2", note: "Instala gdb en MSYS2 o usa WSL." } },
  { id: "pcsx2", command: "pcsx2-qt", purpose: "PS2 emulator debugging and logs", versionArgs: ["--version"], install: { kind: "manual", command: "winget install PCSX2Team.PCSX2", note: "Ultima: https://pcsx2.net/downloads" } },
  { id: "ps2-gcc", command: "mips64r5900el-ps2-elf-gcc", purpose: "PS2 EE toolchain compilation", versionArgs: ["--version"], install: { kind: "manual", command: "https://github.com/ps2dev/ps2dev", note: "Instala PS2DEV toolchain (latest). Define PS2DEV y agrega bin al PATH." } },
  { id: "ps2-objdump", command: "mips64r5900el-ps2-elf-objdump", purpose: "PS2 ELF disassembly and sections", versionArgs: ["--version"], install: { kind: "manual", command: "https://github.com/ps2dev/ps2dev", note: "Incluido en PS2DEV toolchain." } },
  { id: "git", command: "git", purpose: "Repository history and diffs", versionArgs: ["--version"], install: { kind: "system", command: "winget install Git.Git" } },
  { id: "make", command: "make", purpose: "Project build driver", versionArgs: ["--version"], install: { kind: "system", command: "winget install ezwinports.make", note: "O usa MSYS2: pacman -S make" } },
  { id: "cmake", command: "cmake", purpose: "Project build driver", versionArgs: ["--version"], install: { kind: "system", command: "winget install Kitware.CMake" } },
  { id: "ninja", command: "ninja", purpose: "Project build driver", versionArgs: ["--version"], install: { kind: "system", command: "winget install Ninja-build.Ninja" } },
  { id: "splat", command: "splat", purpose: "N64 ROM/ELF segmentation and asset metadata", versionArgs: ["--version"], install: { kind: "python", command: `${PIP} splat64` } },
  { id: "n64recomp", command: "N64Recomp", purpose: "N64 static recompilation to C/C++", versionArgs: ["--help"], install: { kind: "manual", command: "https://github.com/N64Recomp/N64Recomp/releases", note: "Descarga ultima release y coloca el bin en tools/bin." } },
  { id: "m2c", command: "m2c", purpose: "MIPS assembly to C reconstruction aid", versionArgs: ["--help"], install: { kind: "python", command: `${PIP} m2c` } },
  { id: "asm-differ", command: "asm-differ", purpose: "Function assembly matching and regression diffs", versionArgs: ["--help"], install: { kind: "python", command: `${PIP} asm-differ` } },
  { id: "ps2client", command: "ps2client", purpose: "PS2 development network client", versionArgs: ["--help"], install: { kind: "manual", command: "https://github.com/ps2dev/ps2client/releases", note: "Incluido en PS2DEV; o descarga binario a tools/bin." } },
  { id: "ps2-packer", command: "ps2-packer", purpose: "Optional PS2 ELF packaging", versionArgs: ["--help"], install: { kind: "manual", command: "https://github.com/ps2dev/ps2-packer", note: "Incluido en PS2DEV." } },
  { id: "mkisofs", command: "mkisofs", purpose: "Build a PS2 ISO filesystem from an authorized project tree", versionArgs: ["--version"], install: { kind: "manual", command: "https://github.com/ps2dev/ps2sdk-ports", note: "Alternativa: usa genisoimage (winget install cdrkit)." } },
  { id: "genisoimage", command: "genisoimage", purpose: "Build a PS2 ISO filesystem from an authorized project tree", versionArgs: ["--version"], install: { kind: "system", command: "winget install cdrkit" } },
  { id: "pine", command: "pine", purpose: "PCSX2 IPC validation client", versionArgs: ["--help"], install: { kind: "python", command: `${PIP} ps2-pine` } },
  { id: "spimdisasm", command: "spimdisasm", purpose: "N64 MIPS disassembly and symbol metadata", versionArgs: ["--version"], install: { kind: "python", command: `${PIP} spimdisasm` } },
  { id: "RSPRecomp", command: "RSPRecomp", purpose: "RSP microcode recompilation", versionArgs: ["--help"], install: { kind: "manual", command: "https://github.com/N64Recomp/RSPRecomp/releases", note: "Descarga ultima release y coloca el bin en tools/bin." } },
  { id: "objdiff", command: "objdiff", purpose: "Object-level matching and regression diff", versionArgs: ["--version"], install: { kind: "manual", command: "https://github.com/encounter/objdiff/releases", note: "Descarga ultima release y coloca el bin en tools/bin." } },
  { id: "decomp-permuter", command: "decomp-permuter", purpose: "Bounded source permutation search for matching", versionArgs: ["--help"], install: { kind: "python", command: `${PIP} decomp-permuter` } },
  { id: "rizin", command: "rz-bin", purpose: "Optional binary analysis and cross-reference inspection", versionArgs: ["-v"], install: { kind: "system", command: "winget install Rizin.Rizin", note: "Ultima: https://github.com/rizinorg/rizin/releases" } },
  { id: "isoinfo", command: "isoinfo", purpose: "Read-only ISO filesystem verification", versionArgs: ["-version"], install: { kind: "system", command: "winget install cdrkit" } },
  { id: "7z", command: "7z", purpose: "Read-only ISO archive listing fallback", versionArgs: ["-h"], install: { kind: "system", command: "winget install 7zip.7zip" } }
];

let cache: AdapterStatus[] | null = null;

function bundledDirs(): string[] {
  const dirs = [
    path.resolve(config.workspaceRoots[0] ?? process.cwd(), "tools", "bin"),
    path.resolve(config.workspaceRoots[0] ?? process.cwd(), ".retrace-tools", "bin"),
    path.resolve(config.dataDir, "tools", "bin")
  ];
  return [...new Set(dirs)];
}

function resolveCommand(command: string): { command: string; source: "bundled" | "system" } {
  // absolute path or already qualified
  if (path.isAbsolute(command) || command.includes("/") || command.includes("\\")) return { command, source: "system" };
  const exts = process.platform === "win32" ? ["", ".exe", ".cmd", ".bat"] : [""];
  for (const dir of bundledDirs()) {
    for (const ext of exts) {
      const full = path.join(dir, command + ext);
      if (fs.existsSync(full)) return { command: full, source: "bundled" };
    }
  }
  return { command, source: "system" };
}

async function probeCapstone(): Promise<AdapterStatus> {
  const py = resolveCommand(config.pythonBin);
  const status: AdapterStatus = {
    id: "capstone",
    command: `${py.command} -c "import capstone"`,
    available: false,
    purpose: "Primary MIPS III / R5900 instruction decoder",
    source: py.source,
    install: { kind: "python", command: `${config.pythonBin} -m pip install --upgrade capstone` }
  };
  try {
    const result = await execFile(py.command, ["-c", "import capstone;print(capstone.__version__)"], { timeoutMs: 15000 });
    if (result.code === 0) {
      status.available = true;
      status.version = result.stdout.trim();
    }
  } catch {
    status.available = false;
  }
  return status;
}

export async function detectAdapters(force = false): Promise<AdapterStatus[]> {
  if (cache && !force) return cache;
  const statuses: AdapterStatus[] = [];
  for (const candidate of CANDIDATES) {
    const resolved = resolveCommand(candidate.command);
    const version = await firstLine(resolved.command, candidate.versionArgs);
    statuses.push({
      id: candidate.id,
      command: resolved.command,
      available: version !== null,
      version: version ?? undefined,
      purpose: candidate.purpose,
      source: resolved.source,
      install: candidate.install
    });
  }
  statuses.push(await probeCapstone());
  // also probe pyelftools (used by python side)
  const py = resolveCommand(config.pythonBin);
  try {
    const r = await execFile(py.command, ["-c", "import elftools; from elftools import __version__ as v; print(v)"], { timeoutMs: 15000 });
    // not in AdapterId union as separate id; expose via capstone-adjacent note? skip; keep simple
    void r;
  } catch { /* optional */ }
  cache = statuses;
  return statuses;
}

export async function adapter(id: AdapterId): Promise<AdapterStatus | undefined> {
  const statuses = await detectAdapters();
  return statuses.find((entry) => entry.id === id);
}

export async function requireAdapter(id: AdapterId): Promise<AdapterStatus> {
  const status = await adapter(id);
  if (!status || !status.available) {
    throw new AdapterUnavailableError(id);
  }
  return status;
}

export function installHintFor(id: AdapterId): InstallHint | undefined {
  if (id === "capstone") return { kind: "python", command: `${config.pythonBin} -m pip install --upgrade capstone` };
  const c = CANDIDATES.find((x) => x.id === id);
  return c?.install;
}

export function installPlan(ids?: AdapterId[]): Array<{ id: AdapterId; install: InstallHint; purpose: string; available: boolean } & { command: string }> {
  const wanted = ids && ids.length > 0 ? new Set(ids) : null;
  const list = CANDIDATES.filter((c) => !wanted || wanted.has(c.id)).map((c) => ({
    id: c.id,
    install: c.install,
    purpose: c.purpose,
    available: false,
    command: resolveCommand(c.command).command
  }));
  // include capstone
  if (!wanted || wanted.has("capstone")) {
    list.push({ id: "capstone", install: { kind: "python", command: `${config.pythonBin} -m pip install --upgrade capstone` }, purpose: "Primary MIPS III / R5900 instruction decoder", available: false, command: config.pythonBin });
  }
  return list;
}

export async function installTools(ids: AdapterId[], confirm: boolean): Promise<{ installed: Array<{ id: AdapterId; ok: boolean; output: string; command: string }>; skipped: string[]; note: string }>{
  const plan = installPlan(ids).filter((p) => ids.includes(p.id));
  const installed: Array<{ id: AdapterId; ok: boolean; output: string; command: string }> = [];
  const skipped: string[] = [];
  if (!confirm) {
    return { installed, skipped: plan.map((p) => p.id), note: "Dry-run: pasa confirm=true para ejecutar la instalacion automatica." };
  }
  for (const item of plan) {
    if (item.install.kind === "manual") {
      skipped.push(`${item.id}: manual -> ${item.install.command} ${item.install.note ?? ""}`.trim());
      continue;
    }
    // run install command through shell via cmd/powershell? we need shell here; but execFile is no-shell.
    // Use platform shell explicitly.
    const shell = process.platform === "win32" ? "powershell.exe" : "sh";
    const shellArgs = process.platform === "win32" ? ["-NoProfile", "-Command", item.install.command] : ["-lc", item.install.command];
    try {
      const r = await execFile(shell, shellArgs, { timeoutMs: 10 * 60 * 1000, maxBytes: 8 * 1024 * 1024 });
      const out = `${r.stdout}\n${r.stderr}`.trim().slice(-4000);
      installed.push({ id: item.id, ok: r.code === 0, output: out || `(exit ${r.code})`, command: item.install.command });
    } catch (err) {
      installed.push({ id: item.id, ok: false, output: err instanceof Error ? err.message : String(err), command: item.install.command });
    }
  }
  cache = null;
  await detectAdapters(true);
  return { installed, skipped, note: "Instalacion intentada. Revisa resultados; herramientas manuales requieren descarga." };
}

export class AdapterUnavailableError extends Error {
  readonly adapterId: AdapterId;
  constructor(id: AdapterId) {
    const hint = installHintFor(id);
    super(
      `Falta la herramienta "${id}". ${hint ? `Instalacion: ${hint.command}` : "Instalala manualmente."} ` +
      `Tambien puedes usar retrace_install_tools para instalar automaticamente (cuando sea posible).`
    );
    this.name = "AdapterUnavailableError";
    this.adapterId = id;
  }
}

export function toolManifest() {
  return {
    localToolDirs: bundledDirs(),
    tools: CANDIDATES.map((c) => ({ id: c.id, command: c.command, purpose: c.purpose, install: c.install })),
    pythonPackages: [
      { id: "capstone", command: `${config.pythonBin} -m pip install --upgrade capstone` },
      { id: "pyelftools", command: `${config.pythonBin} -m pip install --upgrade pyelftools` }
    ],
    note: "Retrace busca primero en tools/bin dentro del repo (o .retrace-tools/bin). Coloca binarios ahi para uso directo sin PATH."
  };
}



