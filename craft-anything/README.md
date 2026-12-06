# Craft Anything (MVP) - N64 -> PS2

App desktop en **Python + Tkinter** (estilo Craft Anything) para porting N64 -> PS2
usando **Retrace MCP** + un agente IA (**OpenCode / Claude Code / Codex**) que trabaja solo.

## Flujo automatico

`START (flujo completo + port IA)` ejecuta, en orden:

1. **Instalar dependencias** - Python (capstone/pyelftools), make portable, PS2DEV/PS2SDK
   (~270 MB), DLLs runtime de MSYS2 y tools de Retrace. Todo desde la app.
2. **Study** - verifica Retrace, instala tools base y guarda el contexto de la ROM.
3. **Build** - crea la estructura del proyecto PS2 (`source/ assets/ retrace/ build/ dist/ docs/`).
4. **PORT automatico (IA)** - escribe `retrace/TASK.md`, configura el servidor MCP `retrace`
   dentro del proyecto y lanza el agente IA **sin interaccion**. El agente analiza la ROM con
   Retrace (`retrace_probe`, `port_n64_to_ps2_readiness`, `rom_inspect`, `rom_find_code_regions`,
   `mips_disassemble`, ...), escribe el port en `source/` y compila con `make`.
   Si falla, mete el log de compilacion en la siguiente iteracion y reintenta (1-10 veces).
5. **Check** - compila el proyecto (`make` + PS2SDK).
6. **Ready** - genera `game.elf` / ISO si hay `mkisofs`.

Cada boton tambien funciona por separado (`1. Study`, `2. Build`, `3. PORT automatico`, ...).

## Agente IA

- **OpenCode** (por defecto): `opencode run --auto "<msg>"` en la carpeta del proyecto.
  La app escribe `opencode.json` con el MCP `retrace`.
- **Claude Code**: `claude -p --dangerously-skip-permissions --mcp-config retrace/claude_mcp.json
  --strict-mcp-config "<msg>"`. Tambien deja `.mcp.json` en el proyecto.
- **Codex**: `codex exec` con overrides `-c mcp_servers.retrace.command=...`.
- **Otro**: escribe tu comando. Placeholders: `{task}` (= `retrace/TASK.md`), `{project}`,
  `{prompt}`.

Campos de la UI:

| Campo | Uso |
|---|---|
| `Proveedor IA` | OpenCode / Claude Code / Codex / Otro |
| `Modelo IA` | opcional, p.ej. `anthropic/claude-sonnet-4` (OpenCode) o alias de Claude/Codex |
| `Iteraciones IA` | cuantas veces reintenta agente + compilacion (1-10, default 3) |
| `Auto-aprobar` | deja al agente editar archivos y ejecutar `make` sin pedir permiso |
| `Comando IA` | solo para `Otro`; vacio = comando automatico del proveedor |

Evidencia por iteracion en `retrace/logs/agent_iterN.log`, `retrace/logs/build_iterN.log`.
Si compila, se escribe `retrace/PORT_DONE.md`.

## Bases que usa
- Retrace MCP local (este repo). La app compila `dist/` automaticamente
  (`npm install` + `npm run build`) si falta.
- Toolchain PS2DEV/PS2SDK en `<salida>/_tools/ps2dev`; `make` en `<salida>/_tools/bin`.
- La app pasa `PS2DEV`, `PS2SDK` y los `bin/` al PATH de los procesos hijos,
  incluido el agente, para que `make` funcione desde el primer intento.

## Ejecutar
Doble click en `run.bat` (recomendado), o:

```bash
python app.py
```

Si la app falla al arrancar, el detalle queda en `app-error.log`.

## Dependencias
- Python 3.10+ (Tkinter incluido en el instalador de Windows).
- Node.js 20+ (para compilar/ejecutar Retrace MCP local).
- Un CLI de agente en el PATH: `opencode`, `claude` o `codex`.
  Instalacion: `npm i -g @opencode/cli`, `@anthropic-ai/claude-code` o `@openai/codex`.
- GNU make + PS2DEV/PS2SDK: el boton `Instalar dependencias` los descarga solo.
  Sin ellos, `Check` avisa en el log.

## Nota
MVP asistido por evidencia. No promete port perfecto de cualquier ROM: el agente itera hasta
compilar, y `Ready` produce el artefacto. Usa solo ROMs legales.
