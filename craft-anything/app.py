import json
import io
import os
import queue
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import traceback
import urllib.request
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from datetime import datetime

APP_TITLE = "Craft Anything - N64 -> PS2 (MVP)"

DEFAULT_MAKEFILE = """# Makefile PS2 (Craft Anything) - autocontenido, no depende de samples/
EE_BIN = game.elf
EE_OBJS = src/main.o src/game_port.o

EE_TOOL_PREFIX ?= mips64r5900el-ps2-elf-
EE_CC = $(EE_TOOL_PREFIX)gcc
EE_CFLAGS = -D_EE -G0 -O2 -Wall -Iinclude -I$(PS2SDK)/ee/include -I$(PS2SDK)/common/include
EE_LDFLAGS = -L$(PS2SDK)/ee/lib -Wl,-zmax-page-size=128
EE_LIBS = -ldebug
EE_LINKFILE ?= $(PS2SDK)/ee/startup/linkfile

all: $(EE_BIN)

%.o: %.c
\t$(EE_CC) $(EE_CFLAGS) -c $< -o $@

$(EE_BIN): $(EE_OBJS)
\t$(EE_CC) -T$(EE_LINKFILE) -o $(EE_BIN) $(EE_OBJS) $(EE_LDFLAGS) $(EE_LIBS)

clean:
\t-del /Q /F $(subst /,\\,$(EE_OBJS) $(EE_BIN)) 2>NUL

.PHONY: all clean
"""

DEFAULT_MAIN_C = """#include <tamtypes.h>
#include <kernel.h>
#include <debug.h>
#include <unistd.h>
#include "game_port.h"

int main(void) {
    init_scr();
    scr_printf("Craft Anything N64->PS2\\n");
    scr_printf("Proyecto base generado.\\n");
    game_port_init();
    while (1) { game_port_frame(); sleep(1); }
    return 0;
}
"""

DEFAULT_HEADER = """#ifndef GAME_PORT_H
#define GAME_PORT_H
void game_port_init(void);
void game_port_frame(void);
#endif
"""

DEFAULT_PORT_C = """#include "game_port.h"
#include <debug.h>
void game_port_init(void) { scr_printf("[init] stub de port listo\\n"); }
void game_port_frame(void) { /* TODO: portar logica ROM N64 con Retrace+IA */ }
"""

PORTING_NOTES = """# Notas N64 -> PS2
Generado por Craft Anything (MVP).
Usa Retrace MCP + agente IA:
1) retrace_probe
2) port_n64_to_ps2_readiness
3) retrace_install_tools (preset porting)
4) desensamble/analisis MIPS R4300i
5) mapear RDP/RSP/audio/input/memoria -> PS2
6) implementar source/
7) build ELF/ISO y probar en PCSX2
No marcar portado sin evidencia runtime.
"""


def sanitize_name(name: str) -> str:
    out = []
    for c in name.strip():
        out.append(c if (c.isalnum() or c in "-_") else "-")
    s = "".join(out).strip("-").lower()
    return s or "proyecto-ps2"


def write_if_missing(path: Path, text: str) -> None:
    """Crea el archivo solo si no existe (no pisa trabajo del usuario)."""
    p = Path(path)
    if p.exists():
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def find_powershell() -> str:
    """Windows PowerShell 5.1 o PowerShell 7 (pwsh)."""
    for name in ("powershell", "pwsh"):
        exe = shutil.which(name)
        if exe:
            return exe
    return "powershell"


def find_local_repo() -> Path | None:
    """Busca el repo retrace-mcp (package.json con el nombre esperado)."""
    here = Path(__file__).resolve().parent
    for cand in [here, *here.parents]:
        pkg = cand / "package.json"
        if not pkg.is_file():
            continue
        try:
            data = json.loads(pkg.read_text(encoding="utf-8"))
        except Exception:
            continue
        if data.get("name") == "@anthoo582/retrace-mcp":
            return cand
    return None


# --- PS2DEV Windows: DLLs runtime de MSYS2 mingw32 que el toolchain no trae ---
MSYS2_W32_URL = "https://mirror.msys2.org/mingw/mingw32/"
PS2DEV_RUNTIME_PKGS = [
    ("libwinpthread", "libwinpthread-1.dll"),
    ("libiconv", "libiconv-2.dll"),
    ("gmp", "libgmp-10.dll"),
    ("mpfr", "libmpfr-6.dll"),
    ("mpc", "libmpc-3.dll"),
    ("isl", "libisl-23.dll"),
    ("zstd", "libzstd.dll"),
    ("gcc-libs", "libgcc_s_dw2-1.dll"),
]


def _http_get(url: str, timeout: int = 180) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        return urllib.request.urlopen(req, timeout=timeout).read()
    except Exception:
        # el mirror a veces da 403 a urllib; curl.exe siempre esta en Windows 10+
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "dl.bin"
            subprocess.run(
                ["curl.exe", "-sL", "--retry", "3", "-o", str(out), url],
                check=True,
                capture_output=True,
            )
            return out.read_bytes()


def _msys2_package_names() -> list[str]:
    html = _http_get(MSYS2_W32_URL).decode("utf-8", "replace")
    return re.findall(r'href="([^"]+\.pkg\.tar\.zst)"', html)


def _pick_packages(listing: list[str]) -> list[tuple[str, list[str]]]:
    """Devuelve [(dll_esperada, [paquetes candidatos de mas nuevo a mas viejo])]."""
    picked = []
    for prefix, dll in PS2DEV_RUNTIME_PKGS:
        pat = re.compile(rf"^mingw-w64-i686-{re.escape(prefix)}-[0-9]")
        if prefix == "libwinpthread":
            pat = re.compile(r"^mingw-w64-i686-libwinpthread(-git)?-[0-9]")
        cands = [
            n for n in listing
            if pat.match(n) and not any(x in n for x in ("-dev", "-debug", "-doc"))
        ]
        picked.append((dll, list(reversed(cands))))
    return picked


def _extract_dlls(pkg_name: str, data: bytes, tmpdir: Path) -> dict[str, bytes]:
    """Saca los .dll de /bin/ dentro de un .pkg.tar.zst (zstandard o tar.exe)."""
    result: dict[str, bytes] = {}
    try:
        import zstandard  # type: ignore

        raw = zstandard.ZstdDecompressor().decompress(data, max_output_size=600 * 1024 * 1024)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
            for m in tf.getmembers():
                low = m.name.lower()
                if m.isfile() and "/bin/" in low and low.endswith(".dll"):
                    f = tf.extractfile(m)
                    if f:
                        result[os.path.basename(m.name)] = f.read()
        return result
    except Exception:
        pass

    pkg_file = tmpdir / "pkg.tar.zst"
    pkg_file.write_bytes(data)
    outdir = tmpdir / "pkg"
    outdir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar.exe", "-xf", str(pkg_file), "-C", str(outdir)], capture_output=True)
    for dll in outdir.rglob("*.dll"):
        if "bin" in [p.lower() for p in dll.parts]:
            result[dll.name] = dll.read_bytes()
    return result


def install_ps2dev_runtime_dlls(ps2dev_root: Path, log) -> bool:
    """Copia las DLLs runtime que faltan en ee/bin, iop/bin, dvp/bin y bin."""
    dests = {ps2dev_root / "bin"}
    for sub in ("ee", "iop", "dvp"):
        dests.add(ps2dev_root / sub / "bin")
    for cc1 in ps2dev_root.rglob("cc1.exe"):
        dests.add(cc1.parent)

    try:
        listing = _msys2_package_names()
    except Exception as e:
        log(f"[warn] No pude leer el indice de MSYS2: {e}")
        return False

    log(f"[info] MSYS2 mingw32: {len(listing)} paquetes disponibles.")
    have_any = False
    with tempfile.TemporaryDirectory() as td:
        tmpdir = Path(td)
        for dll, candidates in _pick_packages(listing):
            if not candidates:
                log(f"[warn] Sin paquete MSYS2 para {dll}")
                continue
            got = False
            for pkg in candidates:
                try:
                    data = _http_get(MSYS2_W32_URL + pkg)
                    dlls = _extract_dlls(pkg, data, tmpdir)
                except Exception as e:
                    log(f"[warn] Fallo {pkg}: {e}")
                    continue
                if dll not in dlls:
                    continue
                for d in dests:
                    d.mkdir(parents=True, exist_ok=True)
                    (d / dll).write_bytes(dlls[dll])
                # otras DLLs del mismo paquete (dependencias)
                for name, blob in dlls.items():
                    for d in dests:
                        target = d / name
                        if not target.exists():
                            target.write_bytes(blob)
                log(f"[ok] {dll}  <- {pkg}")
                got = True
                have_any = True
                break
            if not got:
                log(f"[warn] No encontre {dll} en MSYS2 (prueba manual).")
    return have_any


class CraftApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1100x720")
        self.minsize(980, 640)

        # Cola para que los hilos de trabajo no toquen Tkinter directamente.
        self._ui_queue = queue.Queue()
        self._log_buffer = []
        self._log_lock = threading.Lock()
        self._busy = False
        self.work_dir = Path(__file__).resolve().parent

        self.rom_path = tk.StringVar()
        self.output_base = tk.StringVar()
        self.project_name = tk.StringVar(value="mi-juego-ps2")
        self.provider = tk.StringVar(value="OpenCode")
        self.retrace_cmd = tk.StringVar(value=self._default_retrace_cmd())
        self.agent_cmd = tk.StringVar(value="")
        self.agent_model = tk.StringVar(value="")
        self.agent_iters = tk.StringVar(value="3")
        self.agent_auto = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Listo. Elige ROM, carpeta y proveedor IA.")

        self._build_ui()
        self._pump_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.log("Craft Anything (N64 -> PS2) MVP")
        self.log("Flujo automatico: Deps -> Study -> Build -> PORT IA -> Ready")
        self.log("El agente IA (OpenCode/Claude/Codex) trabaja solo y compila hasta game.elf.\n")

    def _pump_ui(self):
        """Ejecuta en el hilo principal lo que encolaron los hilos de trabajo."""
        try:
            while True:
                fn, args = self._ui_queue.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    pass
        except queue.Empty:
            pass
        try:
            self.after(80, self._pump_ui)
        except tk.TclError:
            pass

    def _on_close(self):
        self._busy = False
        self.destroy()

    def _default_retrace_cmd(self) -> str:
        # Prefer local repo build (real, funcional). El paquete npm no esta publicado.
        repo = find_local_repo()
        if repo is not None:
            return f'node "{repo / "dist" / "index.js"}"'
        here = Path(__file__).resolve().parent
        candidates = [
            here.parent / "dist" / "index.js",  # when app inside retrace-mcp repo
            here / "retrace-mcp" / "dist" / "index.js",
        ]
        for c in candidates:
            if c.exists():
                return f'node "{c}"'
        return "retrace-mcp"

    def _build_ui(self):
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Craft Anything  -  N64 -> PS2", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(top, text="Simple: elige ROM, carpeta y proveedor IA. Luego START.").pack(anchor="w")

        main = ttk.Frame(self, padding=(10, 0, 10, 10))
        main.pack(fill="both", expand=True)

        left = ttk.Frame(main)
        left.pack(side="left", fill="y", padx=(0, 10))

        form = ttk.LabelFrame(left, text="Proyecto", padding=10)
        form.pack(fill="x")

        self._row_file(form, "ROM N64 (legal)", self.rom_path, self.pick_rom, 0)
        self._row_dir(form, "Carpeta salida", self.output_base, self.pick_output, 1)

        ttk.Label(form, text="Nombre proyecto").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.project_name, width=42).grid(row=2, column=1, sticky="we", pady=4)

        ttk.Label(form, text="Proveedor IA").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Combobox(form, textvariable=self.provider, values=["OpenCode", "Claude Code", "Codex", "Otro"], state="readonly", width=39).grid(row=3, column=1, sticky="we", pady=4)

        ttk.Label(form, text="Comando Retrace MCP").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.retrace_cmd, width=42).grid(row=4, column=1, sticky="we", pady=4)

        ttk.Label(form, text="Modelo IA (opcional)").grid(row=5, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.agent_model, width=42).grid(row=5, column=1, sticky="we", pady=4)

        ttk.Label(form, text="Iteraciones IA").grid(row=6, column=0, sticky="w", pady=4)
        ttk.Spinbox(form, from_=1, to=10, textvariable=self.agent_iters, width=6).grid(row=6, column=1, sticky="w", pady=4)

        ttk.Checkbutton(form, text="Auto-aprobar permisos del agente (edita y compila solo)", variable=self.agent_auto).grid(row=7, column=0, columnspan=2, sticky="w", pady=4)

        ttk.Label(form, text="Comando IA (vacio=auto)").grid(row=8, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.agent_cmd, width=42).grid(row=8, column=1, sticky="we", pady=4)
        form.columnconfigure(1, weight=1)

        actions = ttk.LabelFrame(left, text="Pasos (Craft Anything)", padding=10)
        actions.pack(fill="x", pady=(10, 0))
        ttk.Button(actions, text="START (flujo completo + port IA)", command=lambda: self.run_bg(self.start_all)).pack(fill="x", pady=2)
        ttk.Button(actions, text="Instalar dependencias (auto)", command=lambda: self.run_bg(self.step_install_deps)).pack(fill="x", pady=2)
        ttk.Separator(actions).pack(fill="x", pady=6)
        ttk.Button(actions, text="1. Study (analizar ROM + tools + prompt)", command=lambda: self.run_bg(self.step_study)).pack(fill="x", pady=2)
        ttk.Button(actions, text="2. Build (crear proyecto PS2 base)", command=lambda: self.run_bg(self.step_build)).pack(fill="x", pady=2)
        ttk.Button(actions, text="3. PORT automatico (agente IA)", command=lambda: self.run_bg(self.step_port)).pack(fill="x", pady=2)
        ttk.Button(actions, text="4. Check (compilar)", command=lambda: self.run_bg(self.step_check)).pack(fill="x", pady=2)
        ttk.Button(actions, text="5. Ready (ISO/artefacto final)", command=lambda: self.run_bg(self.step_ready)).pack(fill="x", pady=2)
        ttk.Separator(actions).pack(fill="x", pady=6)
        ttk.Button(actions, text="Abrir carpeta proyecto", command=self.open_project_folder).pack(fill="x", pady=2)
        ttk.Button(actions, text="Limpiar log", command=self.clear_log).pack(fill="x", pady=2)

        ttk.Label(left, textvariable=self.status, wraplength=420).pack(anchor="w", pady=(10, 0))

        right = ttk.LabelFrame(main, text="Log", padding=10)
        right.pack(side="left", fill="both", expand=True)
        self.log_text = tk.Text(right, wrap="word", font=("Consolas", 10))
        self.log_text.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(right, orient="vertical", command=self.log_text.yview)
        scroll.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=scroll.set)

        bottom = ttk.Frame(self, padding=(10, 0, 10, 10))
        bottom.pack(fill="x")
        ttk.Label(bottom, text="MVP honesto: asistido por evidencia con Retrace MCP. No promete port automatico perfecto de cualquier ROM.").pack(anchor="w")

    def _row_file(self, parent, label, var, cmd, row):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        box = ttk.Frame(parent)
        box.grid(row=row, column=1, sticky="we", pady=4)
        ttk.Entry(box, textvariable=var, width=34).pack(side="left", fill="x", expand=True)
        ttk.Button(box, text="...", width=4, command=cmd).pack(side="left", padx=(6, 0))

    def _row_dir(self, parent, label, var, cmd, row):
        self._row_file(parent, label, var, cmd, row)

    def log(self, msg: str):
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        with self._log_lock:
            self._log_buffer.append(line)
        if threading.current_thread() is not threading.main_thread():
            self._ui_queue.put((self._show_log_line, (line,)))
            return
        self._show_log_line(line)

    def _show_log_line(self, line: str):
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")

    def log_snapshot(self) -> str:
        with self._log_lock:
            return "\n".join(self._log_buffer) + "\n"

    def clear_log(self):
        with self._log_lock:
            self._log_buffer.clear()
        self.log_text.delete("1.0", "end")

    def set_status(self, msg: str):
        if threading.current_thread() is not threading.main_thread():
            self._ui_queue.put((self.set_status, (msg,)))
            return
        self.status.set(msg)

    def pick_rom(self):
        p = filedialog.askopenfilename(title="Seleccionar ROM N64", filetypes=[("N64 ROM", "*.z64 *.n64 *.v64 *.bin"), ("Todos", "*.*")])
        if p:
            self.rom_path.set(p)
            if self.project_name.get().strip() in ("", "mi-juego-ps2"):
                self.project_name.set(sanitize_name(Path(p).stem) + "-ps2")

    def pick_output(self):
        p = filedialog.askdirectory(title="Seleccionar carpeta de salida")
        if p:
            self.output_base.set(p)

    def project_dir(self) -> Path:
        return Path(self.output_base.get().strip()) / sanitize_name(self.project_name.get().strip())

    def ensure_scaffold(self) -> Path | None:
        if not self.output_base.get().strip():
            self.set_status("Falta carpeta de salida.")
            return None
        if not self.project_name.get().strip():
            self.set_status("Falta nombre de proyecto.")
            return None
        d = self.project_dir()
        for sub in ["source/src", "source/include", "assets", "retrace/logs", "build", "dist", "docs"]:
            (d / sub).mkdir(parents=True, exist_ok=True)
        manifest = {
            "name": self.project_name.get().strip(),
            "provider": self.provider.get(),
            "rom": self.rom_path.get().strip(),
            "createdAt": datetime.now().isoformat(timespec="seconds"),
            "pipeline": ["study", "build", "port", "check", "ready"],
            "retrace": {
                "server": "@anthoo582/retrace-mcp",
                "recommended": ["retrace_probe", "port_n64_to_ps2_readiness", "retrace_install_tools", "mips_disassemble", "generate_ps2_project", "create_ps2_project", "build_ps2", "run_pcsx2"]
            }
        }
        (d / "retrace/project.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        write_if_missing(d / "source/Makefile", DEFAULT_MAKEFILE)
        write_if_missing(d / "source/src/main.c", DEFAULT_MAIN_C)
        write_if_missing(d / "source/src/game_port.c", DEFAULT_PORT_C)
        write_if_missing(d / "source/include/game_port.h", DEFAULT_HEADER)
        write_if_missing(d / "README.md", f"# {self.project_name.get().strip()}\n\nProyecto N64->PS2 generado por Craft Anything.\nROM: {self.rom_path.get()}\nProveedor IA: {self.provider.get()}\n\nCarpetas: source/ assets/ retrace/ build/ dist/ docs/\n")
        return d

    def _extra_env(self):
        env = os.environ.copy()
        # try common tool locations
        extra = []
        base = Path(self.output_base.get().strip() or ".")
        candidates = [
            base / "_tools" / "bin",
            base / "_tools" / "ps2dev" / "bin",
            base / "_tools" / "ps2dev" / "usr" / "bin",
            base / "_tools" / "ps2dev" / "ps2sdk" / "bin",
            Path("C:/ps2dev/bin"),
            Path("C:/ps2dev/usr/bin"),
            Path(os.path.expandvars(r"%ProgramFiles%\ezwinports\bin")),
            Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links")),
        ]
        repo = find_local_repo()
        if repo is not None:
            candidates.append(repo / "tools" / "bin")
        # auto-detect ps2sdk wherever it landed
        ps2sdk_dir = None
        for root in [base / "_tools" / "ps2dev", Path("C:/ps2dev")]:
            if root.exists():
                direct = root / "ps2sdk"
                if direct.exists():
                    ps2sdk_dir = direct
                    break
                hits = list(root.rglob("ps2sdk"))
                hits = [h for h in hits if h.is_dir()]
                if hits:
                    # prefer shortest path
                    hits.sort(key=lambda p: len(str(p)))
                    ps2sdk_dir = hits[0]
                    break
        if ps2sdk_dir:
            ps2dev_root = ps2sdk_dir.parent
            env["PS2DEV"] = str(ps2dev_root)
            env["PS2SDK"] = str(ps2sdk_dir)
            for p in [ps2dev_root / "bin", ps2dev_root / "usr" / "bin", ps2sdk_dir / "bin", ps2dev_root / "ee" / "bin", ps2dev_root / "iop" / "bin", ps2dev_root / "dvpsp" / "bin"]:
                if p.exists():
                    candidates.append(p)
        for c in candidates:
            if c.exists():
                s = str(c)
                if s not in extra:
                    extra.append(s)
        if extra:
            env["PATH"] = ";".join(extra + [env.get("PATH","")])
        return env

    def run_cmd(self, title: str, cmd: str, cwd: str | None = None, timeout: int = 3600) -> bool:
        self.set_status(f"Ejecutando: {title}")
        self.log(f"== {title} ==")
        self.log(f"$ {cmd}")
        full_cmd = (
            "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new();"
            "$ErrorActionPreference='Continue';" + cmd
        )
        try:
            proc = subprocess.Popen(
                [find_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", full_cmd],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=cwd or str(self.work_dir),
                env=self._extra_env(),
            )
        except FileNotFoundError as e:
            self.log(f"[error] No se encontro PowerShell: {e}")
            self.set_status("Error: falta PowerShell")
            return False
        except Exception as e:
            self.log(f"[error] {e}")
            self.set_status(f"Error: {e}")
            return False

        def reader():
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    line = line.rstrip()
                    if line:
                        self.log(line)
            except Exception:
                pass

        pump = threading.Thread(target=reader, daemon=True)
        pump.start()

        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
            self.log(f"[error] {title}: tiempo agotado ({timeout}s)")
            self.set_status(f"{title}: timeout")
            return False
        pump.join(timeout=5)

        if code == 0:
            self.log(f"[ok] {title}")
            self.set_status(f"{title}: OK")
            return True
        self.log(f"[error] {title} (exit {code})")
        self.set_status(f"{title}: error ({code})")
        return False

    def run_bg(self, fn):
        if self._busy:
            self.log("[info] Ya hay una tarea en curso. Espera a que termine.")
            return
        self._busy = True

        def runner():
            try:
                fn()
            except Exception:
                self.log("[error] Fallo inesperado:\n" + traceback.format_exc())
                self.set_status("Error inesperado. Revisa el log.")
            finally:
                self._busy = False

        threading.Thread(target=runner, daemon=True).start()

    def start_all(self):
        """Flujo completo: deps -> study -> build -> check -> ready."""
        if not self.rom_path.get().strip():
            self.set_status("Falta seleccionar la ROM N64.")
            self.log("[error] Elige primero la ROM N64.")
            return
        if not self.output_base.get().strip():
            self.set_status("Falta la carpeta de salida.")
            self.log("[error] Elige primero la carpeta de salida.")
            return

        self.log("\n########## FLUJO COMPLETO: INICIO ##########")
        steps = [
            ("Instalar dependencias", self.step_install_deps),
            ("Study", self.step_study),
            ("Build", self.step_build),
            ("PORT automatico (IA)", self.step_port),
            ("Check", self.step_check),
            ("Ready", self.step_ready),
        ]
        for name, fn in steps:
            self.log(f"---------- {name} ----------")
            try:
                result = fn()
            except Exception:
                self.log(f"[error] {name} fallo:\n" + traceback.format_exc())
                result = False
            if result is False:
                self.set_status(f"{name}: fallo. Flujo detenido.")
                self.log(f"########## FLUJO COMPLETO: DETENIDO en {name} ##########")
                return
        self.log("########## FLUJO COMPLETO: FIN ##########")
        self.set_status("Flujo completo terminado. Revisa el log y la carpeta del proyecto.")

    def open_project_folder(self):
        d = self.project_dir()
        target = d if d.exists() else Path(self.output_base.get().strip() or ".")
        if not target.exists():
            self.log("[info] La carpeta aun no existe. Ejecuta Build o START primero.")
            return
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
        except Exception:
            subprocess.Popen(["explorer", str(target)])

    def ensure_retrace(self) -> str:
        """Devuelve un comando Retrace funcional; compila el repo local si falta dist/."""
        cmd = self.retrace_cmd.get().strip()
        repo = find_local_repo()
        if repo is None:
            if not cmd:
                self.log("[warn] No encontre el repo retrace-mcp ni un comando Retrace configurado.")
            return cmd

        dist = repo / "dist" / "index.js"
        if not dist.exists():
            self.log("[info] Retrace local sin compilar. Ejecutando npm install + npm run build...")
            installed = self.run_cmd("Retrace: npm install", "npm install --no-audit --no-fund", cwd=str(repo), timeout=1800)
            built = installed and self.run_cmd("Retrace: npm run build", "npm run build", cwd=str(repo), timeout=1800)
            if built:
                self.log(f"[ok] Retrace compilado: {dist}")
            else:
                self.log("[error] No pude compilar Retrace. Verifica Node.js/npm instalados.")
        if dist.exists():
            cmd = f'node "{dist}"'
            self.retrace_cmd.set(cmd)
        return cmd

    def _find_ps2dev_root(self) -> Path | None:
        base = Path(self.output_base.get().strip() or ".")
        for root in [base / "_tools" / "ps2dev", Path("C:/ps2dev")]:
            if not root.exists():
                continue
            if (root / "ps2sdk").is_dir():
                return root
            hits = [h for h in root.rglob("ps2sdk") if h.is_dir()]
            if hits:
                hits.sort(key=lambda p: len(str(p)))
                return hits[0].parent
        return None

    def _toolchain_works(self, gcc: Path) -> bool:
        try:
            with tempfile.TemporaryDirectory() as td:
                src = Path(td) / "t.c"
                src.write_text("int main(void){return 0;}\n", encoding="utf-8")
                r = subprocess.run(
                    [str(gcc), "-c", str(src), "-o", str(Path(td) / "t.o")],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    env=self._extra_env(),
                    timeout=120,
                )
                if r.returncode != 0 and (r.stdout.strip() or r.stderr.strip()):
                    self.log((r.stdout + r.stderr).strip()[-500:])
                return r.returncode == 0
        except Exception as e:
            self.log(f"[warn] No pude probar ee-gcc: {e}")
            return False

    def _fix_ps2dev_runtime(self) -> None:
        root = self._find_ps2dev_root()
        if root is None:
            self.log("[info] PS2DEV aun no esta; se omite el fix de DLLs.")
            return
        gcc = next(root.rglob("mips64r5900el-ps2-elf-gcc.exe"), None)
        if gcc is None:
            self.log("[info] ee-gcc no encontrado; se omite el fix de DLLs.")
            return

        self.log("[info] Probando toolchain ee-gcc...")
        if self._toolchain_works(gcc):
            self.log("[check] ee-gcc compila correctamente.")
            return

        self.log("[info] ee-gcc no compila: faltan DLLs runtime. Instalando desde MSYS2...")
        self.run_cmd("Deps: Python zstandard", f'& "{sys.executable}" -m pip install --quiet zstandard', timeout=600)
        try:
            got = install_ps2dev_runtime_dlls(root, self.log)
        except Exception:
            self.log("[warn] Fallo el instalador de DLLs:\n" + traceback.format_exc())
            return

        if got and self._toolchain_works(gcc):
            self.log("[ok] Toolchain PS2DEV reparado: ya puede compilar.")
        elif got:
            self.log("[warn] Copie DLLs pero ee-gcc sigue fallando. Revisa el log.")
        else:
            self.log("[warn] No pude reparar el toolchain automaticamente.")

    def step_install_deps(self):
        """Instala dependencias/herramientas automaticamente (lo que se pueda)."""
        self.set_status("Instalando dependencias...")
        retrace = self.ensure_retrace()
        # base python deps for retrace sidecar
        self.run_cmd("Deps: Python (capstone/pyelftools)", f'& "{sys.executable}" -m pip install --upgrade capstone pyelftools')

        try:
            has_winget = subprocess.run(
                [find_powershell(), "-NoProfile", "-NonInteractive", "-Command", "Get-Command winget -ErrorAction SilentlyContinue"],
                capture_output=True,
                text=True,
                errors="replace",
            ).returncode == 0
        except Exception:
            has_winget = False
        if has_winget:
            self.run_cmd("Deps: make (winget)", "winget install --id ezwinports.make -e --accept-source-agreements --accept-package-agreements")
            self.run_cmd("Deps: cmake (winget)", "winget install --id Kitware.CMake -e --accept-source-agreements --accept-package-agreements")
            self.run_cmd("Deps: ninja (winget)", "winget install --id Ninja-build.Ninja -e --accept-source-agreements --accept-package-agreements")
            self.run_cmd("Deps: 7zip (winget)", "winget install --id 7zip.7zip -e --accept-source-agreements --accept-package-agreements")
        else:
            self.log("[info] winget no disponible. Uso descarga directa.")

        # direct download make (portable) into project tools/bin
        tools_bin = Path(self.output_base.get().strip() or ".") / "_tools" / "bin"
        tools_bin.mkdir(parents=True, exist_ok=True)
        make_cmd = f"""
$bin = '{str(tools_bin).replace("'", "''")}'
New-Item -ItemType Directory -Force -Path $bin | Out-Null
$makeExe = Join-Path $bin 'make.exe'
if (!(Test-Path $makeExe)) {{
  $urls = @(
    'https://downloads.sourceforge.net/project/ezwinports/make-4.4.1-without-guile-w32-bin.zip',
    'https://master.dl.sourceforge.net/project/ezwinports/make-4.4.1-without-guile-w32-bin.zip?viasf=1'
  )
  $ok = $false
  foreach ($url in $urls) {{
    try {{
      $zip = Join-Path $bin 'make.zip'
      $tmp = Join-Path $bin 'make_pkg'
      if (Test-Path $zip) {{ Remove-Item -Force $zip }}
      if (Test-Path $tmp) {{ Remove-Item -Recurse -Force $tmp }}
      Write-Host "Descargando make portable desde $url ..."
      $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
      if ($curl) {{
        & $curl.Source -L --retry 3 -o $zip $url | Out-Null
      }} else {{
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -MaximumRedirection 10 -UserAgent 'Mozilla/5.0'
      }}
      if (!(Test-Path $zip)) {{ throw "No se descargo zip" }}
      $bytes = [System.IO.File]::ReadAllBytes($zip)
      if ($bytes.Length -lt 4 -or $bytes[0] -ne 0x50 -or $bytes[1] -ne 0x4B) {{ throw "Archivo descargado no es zip valido (quizas HTML). Se limpia." }}
      Expand-Archive -Force -Path $zip -DestinationPath $tmp
      $found = Get-ChildItem -Recurse $tmp -Filter make.exe | Select-Object -First 1
      if ($found) {{
        Copy-Item $found.FullName $makeExe -Force
        # also copy deps dlls if present
        $binDir = Split-Path $found.FullName -Parent
        Get-ChildItem $binDir -Filter *.dll -ErrorAction SilentlyContinue | ForEach-Object {{ Copy-Item $_.FullName (Join-Path $bin $_.Name) -Force }}
        Write-Host "make.exe instalado en $bin"
        $ok = $true
        break
      }}
    }} catch {{
      Write-Host "Fallo: $($_.Exception.Message)"
      if (Test-Path (Join-Path $bin 'make.zip')) {{ Remove-Item -Force (Join-Path $bin 'make.zip') -ErrorAction SilentlyContinue }}
    }}
  }}
  if (-not $ok) {{
    Write-Host "No pude descargar make automaticamente."
    Write-Host "Opcion manual: descarga make.exe y ponlo en $bin"
  }}
}} else {{ Write-Host "make.exe ya existe en $bin" }}
"""
        self.run_cmd("Deps: make (portable)", make_cmd)

        # retrace tool installer (auto)
        self.run_cmd("Deps: Retrace tools (auto)", f"$env:RETRACE_PYTHON='{sys.executable}'; {retrace} install-tools")

        # PS2DEV (best effort, Windows) - resolve latest asset via GitHub API
        ps2dev = Path(self.output_base.get().strip() or ".") / "_tools" / "ps2dev"
        ps2dev.mkdir(parents=True, exist_ok=True)
        ps2_cmd = f"""
$dest = '{str(ps2dev).replace("'", "''")}'
New-Item -ItemType Directory -Force -Path $dest | Out-Null
$existingSdk = Get-ChildItem -Recurse -Directory $dest -Filter ps2sdk -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $existingSdk) {{
  Write-Host 'Resolviendo release PS2DEV...'
  try {{
    $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/ps2dev/ps2dev/releases/latest' -UseBasicParsing
    $asset = $rel.assets | Where-Object {{ $_.name -match 'windows|win' }} | Select-Object -First 1
    if (-not $asset) {{ $asset = $rel.assets | Select-Object -First 1 }}
    if ($asset) {{
      $name = $asset.name
      $out = Join-Path $dest $name
      Write-Host "Descargando $name ..."
      $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
      if ($curl) {{ & $curl.Source -L -o $out $asset.browser_download_url }} else {{ Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $out -UseBasicParsing }}
      if ($name -match '\\.zip$') {{
        Expand-Archive -Force -Path $out -DestinationPath $dest
      }} elseif ($name -match '\\.tar\\.gz$|\\.tgz$') {{
        $tar = Get-Command tar.exe -ErrorAction SilentlyContinue
        if ($tar) {{ & $tar.Source -xf $out -C $dest }} else {{ throw 'No hay tar.exe para extraer .tar.gz' }}
      }} else {{
        Write-Host "Formato no soportado: $name. Extraelo manual en $dest"
      }}
      $sdk = Get-ChildItem -Recurse -Directory $dest -Filter ps2sdk -ErrorAction SilentlyContinue | Select-Object -First 1
      if ($sdk) {{
        $root = Split-Path $sdk.FullName -Parent
        Write-Host "PS2SDK encontrado en $($sdk.FullName)"
        Write-Host "PS2DEV root sugerido: $root"
        Write-Host "Configura PS2DEV=$root y PS2SDK=$($sdk.FullName) (la app lo detecta al ejecutar)."
      }} else {{
        Write-Host "Descarga completa, pero no se detecto carpeta ps2sdk. Revisa $dest"
      }}
      Write-Host 'PS2DEV instalado (best effort).'
    }} else {{
      Write-Host 'No se encontro asset en release. Manual: https://github.com/ps2dev/ps2dev/releases'
    }}
  }} catch {{
    Write-Host "No se pudo descargar PS2DEV automatico: $($_.Exception.Message)"
    Write-Host 'Manual: https://github.com/ps2dev/ps2dev/releases'
  }}
}} else {{
  $root = Split-Path $existingSdk.FullName -Parent
  Write-Host "PS2DEV ya existe. PS2DEV=$root PS2SDK=$($existingSdk.FullName)"
}}
"""
        self.run_cmd("Deps: PS2SDK/PS2DEV (best effort)", ps2_cmd)

        # Reparar DLLs runtime que faltan en el toolchain Windows de PS2DEV
        self._fix_ps2dev_runtime()

        # quick verify
        env = self._extra_env()
        def which(name):
            for p in env.get('PATH','').split(';'):
                exe = Path(p) / f"{name}.exe"
                if exe.exists(): return str(exe)
            return ''
        for name in ['make','mingw32-make','ee-gcc','mips64r5900el-ps2-elf-gcc']:
            w = which(name)
            self.log(f"[check] {name}: {w or 'NO ENCONTRADO'}")
        self.log(f"[check] PS2DEV={env.get('PS2DEV','(no)')} PS2SDK={env.get('PS2SDK','(no)')}")
        self.log("[info] Si make/PS2SDK faltan, mira errores arriba. Si ya existen, pulsa Check.")
        self.log("[info] Reinicia la app para refrescar PATH si instalaste algo por winget.")
        self.set_status("Instalacion de dependencias terminada (revisa log).")

    def step_study(self):
        if not self.rom_path.get().strip():
            self.set_status("Falta seleccionar ROM.")
            return
        d = self.ensure_scaffold()
        if not d:
            return
        retrace = self.ensure_retrace()
        if not self.run_cmd("Study: comprobar Retrace", f"{retrace} --help"):
            self.log("[warn] Retrace no respondio. Revisa el comando Retrace MCP arriba.")
        self.run_cmd("Study: instalar tools base", f"$env:RETRACE_PYTHON='{sys.executable}'; {retrace} install-tools --only=capstone,pyelftools")
        prompt = f"""PROMPT PARA AGENTE ({self.provider.get()})
Usa MCP retrace-mcp.
ROM: {self.rom_path.get()}
Proyecto: {d}

1) retrace_probe
2) port_n64_to_ps2_readiness {{"romPath":"{self.rom_path.get().replace('\\','/') }"}}
3) retrace_install_tools {{"tools":["porting"],"confirm":true}} (si faltan)
4) rom_inspect / rom_find_code_regions / mips_disassemble (r4300i)
5) generate_ps2_project o create_ps2_project en source/
6) build_ps2 / run_pcsx2
7) guardar evidencia. No marcar portado sin boot real.
"""
        (d / "retrace/AGENT_PROMPT.txt").write_text(prompt, encoding="utf-8")
        (d / "retrace/logs/study.log").write_text(self.log_snapshot(), encoding="utf-8")
        self.log(f"[ok] Prompt agente guardado en {d / 'retrace/AGENT_PROMPT.txt'}")
        self.set_status("Study listo. Usa el prompt con tu agente IA + Retrace MCP.")

    def step_build(self):
        d = self.ensure_scaffold()
        if not d:
            return
        plan = f"# Plan\nROM: {self.rom_path.get()}\n\n- Analizar ROM con retrace\n- Mapear RDP/RSP/audio/input/memoria a PS2\n- Implementar en source/\n- Build ELF + ISO\n- Probar en PCSX2\n"
        (d / "docs/PLAN.md").write_text(plan, encoding="utf-8")
        write_if_missing(d / "docs/PORTING_NOTES.md", PORTING_NOTES)
        self.log(f"[ok] Scaffold PS2 listo en {d}")
        self.set_status("Build scaffold listo. Falta portar logica real con IA + Retrace.")

    # ------------------------------------------------------------------
    # PORT automatico: lanza el agente IA (OpenCode/Claude/Codex) en el
    # proyecto, con Retrace MCP configurado, y compila en bucle.
    # ------------------------------------------------------------------

    def _retrace_command_parts(self) -> list[str] | None:
        """Comando para arrancar el servidor MCP Retrace (lista argv)."""
        repo = find_local_repo()
        if repo is not None:
            dist = repo / "dist" / "index.js"
            if dist.exists():
                return ["node", str(dist)]
        cmd = self.retrace_cmd.get().strip()
        if not cmd:
            return None
        parts = [p.strip('"') for p in re.findall(r'"[^"]*"|\S+', cmd)]
        return parts or None

    @staticmethod
    def _ps_arg(value: str) -> str:
        """Argumento seguro para PowerShell -Command."""
        if value and re.fullmatch(r"[A-Za-z0-9_\-\.:/\\=,+@]+", value):
            return value
        return "'" + value.replace("'", "''") + "'"

    def _write_agent_configs(self, d: Path, parts: list[str] | None) -> None:
        """Escribe la config MCP Retrace que leen OpenCode / Claude / Codex."""
        if not parts:
            self.log("[warn] Sin comando Retrace: el agente no tendra MCP. Genera dist/ o revisa el comando.")
            return
        command = [str(p) for p in parts]
        server = {"type": "local", "command": command}

        # OpenCode: opencode.json del proyecto (cwd del agente).
        # Sin "$schema"/"enabled": OpenCode rechaza el archivo completo si
        # incluye campos que su schema de MCP no espera.
        target = d / "opencode.json"
        cfg: dict = {"mcp": {"servers": {"retrace": server}}}
        if target.is_file():
            try:
                existing = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    existing.setdefault("mcp", {}).setdefault("servers", {})["retrace"] = server
                    cfg = existing
            except Exception:
                pass
        target.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")

        # Claude Code: config stdio + .mcp.json de proyecto
        claude_cfg = {
            "mcpServers": {
                "retrace": {
                    "type": "stdio",
                    "command": command[0],
                    "args": command[1:],
                    "env": {},
                }
            }
        }
        (d / "retrace").mkdir(parents=True, exist_ok=True)
        blob = json.dumps(claude_cfg, indent=2, ensure_ascii=False)
        (d / "retrace/claude_mcp.json").write_text(blob, encoding="utf-8")
        (d / ".mcp.json").write_text(blob, encoding="utf-8")
        self.log(f"[ok] MCP Retrace configurado (OpenCode/Claude) en {d}")

    @staticmethod
    def _which_any(name: str) -> str | None:
        """Busca un CLI tambien entre los shims .ps1/.cmd de npm (Windows)."""
        for cand in (name, name + ".cmd", name + ".exe", name + ".ps1"):
            p = shutil.which(cand)
            if p:
                return p
        npm = Path(os.path.expandvars(r"%APPDATA%\npm"))
        for ext in (".cmd", ".exe", ".ps1"):
            c = npm / (name + ext)
            if c.exists():
                return str(c)
        return None

    def _agent_command(self, d: Path) -> tuple[str, str]:
        """Devuelve (linea PowerShell, etiqueta) para ejecutar el agente."""
        provider = self.provider.get()
        model = self.agent_model.get().strip()
        auto = bool(self.agent_auto.get())
        override = self.agent_cmd.get().strip()
        parts = self._retrace_command_parts()
        message = (
            "Lee el archivo retrace/TASK.md de este proyecto y ejecutalo por completo. "
            "Trabaja sin pedir confirmacion, usa las herramientas MCP retrace y no pares "
            "hasta que 'make' compile game.elf."
        )

        if override:
            prompt = message
            cmd = override
            cmd = cmd.replace("{task}", "retrace/TASK.md")
            cmd = cmd.replace("{project}", str(d))
            cmd = cmd.replace("{prompt}", prompt)
            return cmd, "IA (comando propio)"

        if provider == "Claude Code":
            args = ["claude", "-p", "--output-format", "text"]
            if auto:
                args.append("--dangerously-skip-permissions")
            args += ["--mcp-config", str(d / "retrace/claude_mcp.json"), "--strict-mcp-config"]
            if model:
                args += ["--model", model]
            args.append(message)
            return " ".join(self._ps_arg(a) for a in args), "Claude Code"

        if provider == "Codex":
            args = ["codex", "exec", "--skip-git-repo-check"]
            if auto:
                args.append("--dangerously-bypass-approvals-and-sandbox")
            if parts:
                args += [
                    "-c", f'mcp_servers.retrace.command="{parts[0]}"',
                    "-c", f"mcp_servers.retrace.args={json.dumps([str(p) for p in parts[1:]])}",
                ]
            if model:
                args += ["-m", model]
            args.append(message)
            return " ".join(self._ps_arg(a) for a in args), "Codex"

        # OpenCode (por defecto)
        args = ["opencode", "run"]
        if auto:
            args.append("--auto")
        if model:
            args += ["--model", model]
        args.append(message)
        return " ".join(self._ps_arg(a) for a in args), "OpenCode"

    def _write_agent_task(self, d: Path, iteration: int, last_error: str) -> Path:
        rom = self.rom_path.get().strip()
        source = d / "source"
        task = f"""# TAREA: Port N64 -> PS2 automatico

Eres un agente de porting. Trabaja SOLO, sin pedir confirmacion, hasta que el proyecto compile.

## Datos
- ROM N64: {rom}
- Proyecto PS2: {d}
- Codigo fuente: {source}
- Iteracion: {iteration}
- Entorno: PS2DEV/PS2SDK y `make` ya estan en el PATH de este proceso.

## Objetivo obligatorio
1. Analiza la ROM con las herramientas MCP del servidor `retrace`.
2. Implementa el port real en `source/src/` (main.c, game_port.c, ...).
3. Compila desde `source` con `make`.
4. Itera hasta que `make` termine con exit 0 y exista `source/game.elf`.
5. Guarda notas/evidencia en `retrace/` y `docs/`.

## Herramientas MCP disponibles (servidor `retrace`)
- retrace_probe
- port_n64_to_ps2_readiness
- retrace_install_tools
- rom_inspect
- rom_find_code_regions
- mips_disassemble
- generate_ps2_project / create_ps2_project
- build_ps2
- run_pcsx2

## Reglas
- No marcar el port como terminado si `make` falla o no existe `game.elf`.
- No borres `source/Makefile` ni las rutas de PS2SDK; si necesitas cambiarlo, mantiene la compilacion.
- Trabaja incremental: cambia poco, compila, corrige.
- No descargues contenido con copyright; la ROM la aporta el usuario.
"""
        if last_error:
            task += (
                "\n## Error de compilacion anterior (ultimas lineas)\n"
                "```\n" + last_error[-4000:] + "\n```\n"
            )
        p = d / "retrace/TASK.md"
        p.write_text(task, encoding="utf-8")
        return p

    def step_port(self) -> bool:
        """Bucle: agente IA escribe el port -> compila -> reintenta con el error."""
        if not self.rom_path.get().strip():
            self.set_status("Falta seleccionar la ROM N64.")
            self.log("[error] Elige primero la ROM N64.")
            return False
        d = self.ensure_scaffold()
        if not d:
            return False
        rom = Path(self.rom_path.get().strip())
        if not rom.is_file():
            self.log(f"[warn] La ROM no existe en disco: {rom}")

        retrace = self.ensure_retrace()
        parts = self._retrace_command_parts()
        if not parts and retrace:
            parts = [p.strip('"') for p in re.findall(r'"[^"]*"|\S+', retrace)]
        self._write_agent_configs(d, parts)

        if not self.agent_cmd.get().strip():
            exe = {"OpenCode": "opencode", "Claude Code": "claude", "Codex": "codex"}.get(self.provider.get())
            if exe and not self._which_any(exe):
                self.log(f"[error] El CLI '{exe}' no esta instalado o no esta en el PATH.")
                self.log(f"[info] Instalalo o elige otro proveedor: npm i -g @opencode/cli  ó  @anthropic-ai/claude-code  ó  @openai/codex")
                self.set_status(f"Falta el CLI {exe}.")
                return False

        try:
            iters = max(1, min(10, int(self.agent_iters.get().strip() or "3")))
        except ValueError:
            iters = 3

        self.log(f"\n== PORT automatico: {iters} iteracion(es) con {self.provider.get()} ==")
        last_error = ""
        for i in range(1, iters + 1):
            task = self._write_agent_task(d, i, last_error)
            cmd, label = self._agent_command(d)
            self.log(f"\n---- IA iteracion {i}/{iters}: {label} ----")
            self.log(f"[info] Tarea: {task}")
            self.run_cmd(f"IA {label} (iter {i}/{iters})", cmd, cwd=str(d), timeout=7200)
            (d / f"retrace/logs/agent_iter{i}.log").write_text(self.log_snapshot(), encoding="utf-8")

            self.log(f"\n---- Compilando tras iteracion {i} ----")
            built = self.step_check()
            (d / f"retrace/logs/build_iter{i}.log").write_text(self.log_snapshot(), encoding="utf-8")
            if built:
                self.log(f"[ok] PORT automatico conseguido en la iteracion {i}. game.elf listo.")
                (d / "retrace/PORT_DONE.md").write_text(
                    f"# Port automatico completado\n\n- Iteracion: {i}/{iters}\n- Agente: {self.provider.get()}\n"
                    f"- Fecha: {datetime.now().isoformat(timespec='seconds')}\n- ELF: {d / 'source/game.elf'}\n",
                    encoding="utf-8",
                )
                self.set_status("Port automatico OK: compila game.elf.")
                return True

            try:
                last_error = (d / "retrace/logs/check.log").read_text(encoding="utf-8", errors="replace")
            except Exception:
                last_error = "make fallo (sin log disponible)"
            self.log(f"[warn] Iteracion {i}: no compila todavia. Reintentando con el error en TASK.md.")

        self.log("[error] PORT automatico: se agotaron las iteraciones sin compilar.")
        self.set_status("Port automatico: no compilo. Sube iteraciones o revisa el log/agente.")
        return False

    @staticmethod
    def _ps2sdk_prepare_snippet() -> str:
        return r"""
# PS2SDK a veces trae Makefile.pref_sample / Makefile.eeglobal_sample
if ($env:PS2SDK) {
  $smp = Join-Path $env:PS2SDK 'samples'
  if (Test-Path $smp) {
    $pairs = @(
      @('Makefile.pref_sample', 'Makefile.pref'),
      @('Makefile.eeglobal_sample', 'Makefile.eeglobal')
    )
    foreach ($p in $pairs) {
      $s = Join-Path $smp $p[0]; $t = Join-Path $smp $p[1]
      if ((Test-Path $s) -and -not (Test-Path $t)) { Copy-Item $s $t -Force; Write-Host "PS2SDK: creado $($p[1])" }
    }
  }
}
"""

    def step_check(self):
        d = self.ensure_scaffold()
        if not d:
            return
        src = str(d / "source").replace("'", "''")
        cmd = f"""
{self._ps2sdk_prepare_snippet()}
$make = Get-Command make -ErrorAction SilentlyContinue
if (-not $make) {{ $make = Get-Command mingw32-make -ErrorAction SilentlyContinue }}
if (-not $make) {{ Write-Host 'Falta make. Usa "Instalar dependencias" y reinicia la app.'; exit 1 }}
if (-not $env:PS2SDK) {{ Write-Host 'Falta PS2SDK. Usa "Instalar dependencias" (descarga PS2DEV).'; exit 1 }}
Write-Host "PS2SDK=$env:PS2SDK"
cd '{src}'
& $make.Source
exit $LASTEXITCODE
"""
        ok = self.run_cmd("Check: compilar PS2", cmd)
        (d / "retrace/logs/check.log").write_text(self.log_snapshot(), encoding="utf-8")
        return ok

    def step_ready(self):
        d = self.ensure_scaffold()
        if not d:
            return
        src = str(d / "source").replace("'", "''")
        cmd = f"""
{self._ps2sdk_prepare_snippet()}
$make = Get-Command make -ErrorAction SilentlyContinue
if (-not $make) {{ $make = Get-Command mingw32-make -ErrorAction SilentlyContinue }}
if (-not $make) {{ Write-Host 'Falta make. Usa "Instalar dependencias" y reinicia la app.'; exit 1 }}
if (-not $env:PS2SDK) {{ Write-Host 'Falta PS2SDK. Usa "Instalar dependencias" (descarga PS2DEV).'; exit 1 }}
Write-Host "PS2SDK=$env:PS2SDK"
cd '{src}'
& $make.Source
if ($LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }}
if (Test-Path 'game.elf') {{ Write-Host 'ELF generado: game.elf' }}
$mkiso = Get-Command mkisofs -ErrorAction SilentlyContinue
if (-not $mkiso) {{ $mkiso = Get-Command genisoimage -ErrorAction SilentlyContinue }}
if ($mkiso -and (Test-Path 'game.elf')) {{
  New-Item -ItemType Directory -Force -Path ../build/iso_root | Out-Null
  Copy-Item game.elf ../build/iso_root/SLUS_000.00 -Force
  & $mkiso.Source -o ../build/game.iso ../build/iso_root
  if ($LASTEXITCODE -eq 0) {{ Write-Host 'ISO generada: ../build/game.iso' }} else {{ Write-Host 'Fallo ISO (mkisofs). ELF queda listo.' }}
}} else {{
  Write-Host 'No hay mkisofs/genisoimage; se deja ELF compilado (sin ISO).'
}}
exit 0
"""
        ok = self.run_cmd("Ready: generar ISO/artefacto", cmd)
        if ok:
            self.set_status("Ready completado: revisa carpeta build/ (ELF/ISO) en el proyecto.")
        return ok


def main() -> int:
    try:
        app = CraftApp()
        app.mainloop()
        return 0
    except Exception:
        tb = traceback.format_exc()
        log_path = Path(__file__).resolve().parent / "app-error.log"
        try:
            log_path.write_text(tb, encoding="utf-8")
        except Exception:
            pass
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "Craft Anything - Error",
                f"La app no pudo iniciar.\n\n{tb[-1500:]}\n\nDetalle completo: {log_path}",
            )
            root.destroy()
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())

