import json
import os
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from datetime import datetime

APP_TITLE = "Craft Anything - N64 -> PS2 (MVP)"

DEFAULT_MAKEFILE = """EE_BIN = game.elf
EE_OBJS = src/main.o src/game_port.o
EE_CFLAGS = -Iinclude -O2 -G0 -Wall

all: $(EE_BIN)
clean:\n\trm -f $(EE_OBJS) $(EE_BIN)

# Requiere PS2SDK configurado
include $(PS2SDK)/samples/Makefile.pref
include $(PS2SDK)/samples/Makefile.eeglobal
"""

DEFAULT_MAIN_C = """#include <tamtypes.h>
#include <kernel.h>
#include <sifrpc.h>
#include <debug.h>
#include <unistd.h>
#include "game_port.h"

int main(void) {
    SifInitRpc(0);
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


class CraftApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1100x720")
        self.minsize(980, 640)

        self.rom_path = tk.StringVar()
        self.output_base = tk.StringVar()
        self.project_name = tk.StringVar(value="mi-juego-ps2")
        self.provider = tk.StringVar(value="OpenCode")
        self.retrace_cmd = tk.StringVar(value=self._default_retrace_cmd())
        self.status = tk.StringVar(value="Listo. Elige ROM, carpeta y proveedor IA.")

        self._build_ui()
        self.log("Craft Anything (N64 -> PS2) MVP")
        self.log("Flujo: Study -> Build -> Check -> Ready")
        self.log("Usa Retrace MCP + agente IA. Solo ROMs legales. Sin port magico automatico.\n")

    def _default_retrace_cmd(self) -> str:
        # Prefer local repo build if present (dev mode), else npx package.
        here = Path(__file__).resolve().parent
        candidates = [
            here.parent / "dist" / "index.js",  # when app inside retrace-mcp repo
            here / "retrace-mcp" / "dist" / "index.js",
        ]
        for c in candidates:
            if c.exists():
                return f'node "{c}"'
        # Use npm exec to avoid broken local python shim named retrace-mcp.exe
        return "npm exec --yes -- @anthoo582/retrace-mcp@latest"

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
        form.columnconfigure(1, weight=1)

        actions = ttk.LabelFrame(left, text="Pasos (Craft Anything)", padding=10)
        actions.pack(fill="x", pady=(10, 0))
        ttk.Button(actions, text="START (flujo completo)", command=lambda: self.run_bg(self.start_all)).pack(fill="x", pady=2)
        ttk.Button(actions, text="Instalar dependencias (auto)", command=lambda: self.run_bg(self.step_install_deps)).pack(fill="x", pady=2)
        ttk.Separator(actions).pack(fill="x", pady=6)
        ttk.Button(actions, text="1. Study (analizar ROM + tools + prompt)", command=lambda: self.run_bg(self.step_study)).pack(fill="x", pady=2)
        ttk.Button(actions, text="2. Build (crear proyecto PS2 base)", command=lambda: self.run_bg(self.step_build)).pack(fill="x", pady=2)
        ttk.Button(actions, text="3. Check (compilar)", command=lambda: self.run_bg(self.step_check)).pack(fill="x", pady=2)
        ttk.Button(actions, text="4. Ready (ISO/artefacto final)", command=lambda: self.run_bg(self.step_ready)).pack(fill="x", pady=2)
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
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert("end", f"[{ts}] {msg}\n")
        self.log_text.see("end")
        self.update_idletasks()

    def clear_log(self):
        self.log_text.delete("1.0", "end")

    def set_status(self, msg: str):
        self.status.set(msg)
        self.update_idletasks()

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
            "pipeline": ["study", "build", "check", "ready"],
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

    def run_cmd(self, title: str, cmd: str) -> bool:
        self.set_status(f"Ejecutando: {title}")
        self.log(f"== {title} ==")
        self.log(f"$ {cmd}")
        try:
            proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, cwd=str(Path.cwd()), env=self._extra_env())
            if proc.stdout.strip():
                self.log(proc.stdout.rstrip())
            if proc.stderr.strip():
                self.log(proc.stderr.rstrip())
            if proc.returncode == 0:
                self.log(f"[ok] {title}")
                self.set_status(f"{title}: OK")
                return True
            self.log(f"[error] {title} (exit {proc.returncode})")
            self.set_status(f"{title}: error ({proc.returncode})")
            return False
        except Exception as e:
            self.log(f"[error] {e}")
            self.set_status(f"Error: {e}")
            return False

    def run_bg(self, fn):
        t = threading.Thread(target=fn, daemon=True)
        t.start()

    def step_install_deps(self):
        """Instala dependencias/herramientas automaticamente (lo que se pueda)."""
        self.set_status("Instalando dependencias...")
        # base python deps for retrace sidecar
        self.run_cmd("Deps: Python (capstone/pyelftools)", "python -m pip install --upgrade capstone pyelftools")

        has_winget = subprocess.run(["powershell","-NoProfile","-Command","Get-Command winget -ErrorAction SilentlyContinue"], capture_output=True, text=True).returncode == 0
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
        & $curl.Source -L -o $zip $url | Out-Null
      }} else {{
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -MaximumRedirection 10 -UserAgent 'Mozilla/5.0'
      }}
      if (!(Test-Path $zip)) {{ throw "No se descargo zip" }}
      $head = [System.Text.Encoding]::ASCII.GetString((Get-Content -Path $zip -Encoding Byte -TotalCount 4))
      if ($head -ne 'PK' + [char]3 + [char]4) {{ throw "Archivo descargado no es zip valido (quizas HTML). Se limpia." }}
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
        self.run_cmd("Deps: Retrace tools (auto)", f"{self.retrace_cmd.get().strip()} install-tools")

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

        # Fix missing MinGW runtime DLLs for PS2DEV Windows toolchain (common: libiconv/libwinpthread)
        ps2_cmd2 = f'''
$base = '{str(Path(self.output_base.get().strip() or ".") / "_tools" / "ps2dev").replace("'", "''")}'
$ee = Get-ChildItem -Recurse -Directory $base -Filter ee -ErrorAction SilentlyContinue | Where-Object {{ Test-Path (Join-Path $_.FullName 'bin\\mips64r5900el-ps2-elf-gcc.exe') }} | Select-Object -First 1
if ($ee) {{
  $bins = @((Join-Path $ee.FullName 'bin'))
  foreach ($n in @('iop','dvp')) {{ $x = Get-ChildItem -Recurse -Directory $base -Filter $n -ErrorAction SilentlyContinue | Where-Object {{ Test-Path (Join-Path $_.FullName 'bin') }} | Select-Object -First 1; if ($x) {{ $bins += (Join-Path $x.FullName 'bin') }} }}
  $gcc = Join-Path $ee.FullName 'bin\\mips64r5900el-ps2-elf-gcc.exe'
  $oldEAP = $ErrorActionPreference; $ErrorActionPreference='SilentlyContinue'
  & $gcc --version 2>$null 1>$null
  $gccExit = $LASTEXITCODE
  $ErrorActionPreference=$oldEAP
  if ($gccExit -eq -1073741515 -or $gccExit -eq 3221225781) {{
    Write-Host 'ee-gcc falta DLL runtime; instalando libiconv/libwinpthread (MSYS2)...'
    python -m pip install --quiet zstandard | Out-Null
    $binsStr = ($bins -join '|')
    $tmpBins = Join-Path $env:TEMP 'retrace_ps2_bins.txt'
    Set-Content -Path $tmpBins -Value $binsStr -Encoding UTF8
    $py = @"
import urllib.request, tarfile, io, os, zstandard, tempfile, subprocess
base='https://mirror.msys2.org/mingw/mingw32/'
pkgs=['mingw-w64-i686-libwinpthread-git-12.0.0.r747.g1a99f8514-1-any.pkg.tar.zst','mingw-w64-i686-libiconv-1.19.1-1-any.pkg.tar.zst']
dest_dirs = open(os.path.join(os.environ['TEMP'],'retrace_ps2_bins.txt'),encoding='utf-8-sig').read().strip().split('|')
for pkg in pkgs:
    url=base+pkg
    print('dl', pkg)
    try:
        req=urllib.request.Request(url, headers={{'User-Agent':'Mozilla/5.0'}})
        data=urllib.request.urlopen(req,timeout=60).read()
    except Exception:
        tmp=os.path.join(tempfile.gettempdir(),'_pkg.zst')
        subprocess.check_call(['curl.exe','-L','-o',tmp,url])
        data=open(tmp,'rb').read()
    dctx=zstandard.ZstdDecompressor()
    tarbytes=dctx.decompress(data, max_output_size=500*1024*1024)
    with tarfile.open(fileobj=io.BytesIO(tarbytes)) as tf:
        for m in tf.getmembers():
            if not m.isfile(): continue
            if '/bin/' in m.name.lower() and m.name.lower().endswith('.dll'):
                name=os.path.basename(m.name); f=tf.extractfile(m).read()
                for dd in dest_dirs:
                    os.makedirs(dd, exist_ok=True)
                    out=os.path.join(dd,name)
                    if not os.path.exists(out): open(out,'wb').write(f); print('  wrote', out)
print('ok')
"@
    $tmp = Join-Path $env:TEMP 'retrace_fix_ps2dev.py'
    Set-Content -Path $tmp -Value $py -Encoding UTF8
    python $tmp
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
  }} else {{
    Write-Host "ee-gcc OK (exit $gccExit)."
  }}
}} else {{
  Write-Host 'No se encontro ee-gcc para verificar (PS2DEV puede faltar).'
}}
'''
        self.run_cmd("Deps: fix PS2DEV runtime DLLs", ps2_cmd2)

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
        ok1 = self.run_cmd("Study: comprobar Retrace", f"{self.retrace_cmd.get().strip()} --help")
        self.run_cmd("Study: instalar tools base", f"{self.retrace_cmd.get().strip()} install-tools --only=capstone,pyelftools")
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
        (d / "retrace/logs/study.log").write_text(self.log_text.get("1.0", "end"), encoding="utf-8")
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

    def step_check(self):
        d = self.ensure_scaffold()
        if not d:
            return
        src = str(d / "source").replace("'", "''")
        cmd = f"""
$make = Get-Command make -ErrorAction SilentlyContinue
if (-not $make) {{ $make = Get-Command mingw32-make -ErrorAction SilentlyContinue }}
if (-not $make) {{ Write-Host 'Falta make/PS2SDK. Usa boton Instalar dependencias y reinicia la app.'; exit 1 }}
cd '{src}'
if ($env:PS2SDK) {{ Write-Host "PS2SDK=$env:PS2SDK" }} else {{ Write-Host 'PS2SDK no detectado (puede faltar).'; }}
& $make.Source
"""
        self.run_cmd("Check: compilar PS2", cmd)
        (d / "retrace/logs/check.log").write_text(self.log_text.get("1.0", "end"), encoding="utf-8")

    def step_ready(self):
        d = self.ensure_scaffold()
        if not d:
            return
        src = str(d / "source").replace("'", "''")
        cmd = f"""
$make = Get-Command make -ErrorAction SilentlyContinue
if (-not $make) {{ $make = Get-Command mingw32-make -ErrorAction SilentlyContinue }}
if (-not $make) {{ Write-Host 'Falta make/PS2SDK. Usa boton Instalar dependencias y reinicia la app.'; exit 1 }}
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
"""
        ok = self.run_cmd("Ready: generar ISO/artefacto", cmd)
        if ok:
            self.set_status("Ready completado: revisa carpeta build/ (ELF/ISO) en el proyecto.")
