# Craft Anything (MVP) - N64 -> PS2

App desktop simple en **Python + Tkinter** (estilo Craft Anything) para asistir porting N64 -> PS2 usando **Retrace MCP**.

## Flujo
1. **Study** - verifica Retrace, instala tools base y genera prompt para agente IA.
2. **Build** - crea estructura del proyecto PS2 (`source/ assets/ retrace/ build/ dist/ docs/`).
3. **Check** - compila (make/PS2SDK).
4. **Ready** - genera ISO/artefacto final.

## Bases que usa
- Retrace MCP (`npx @anthoo582/retrace-mcp` o comando configurable).
- Proveedor IA seleccionable: OpenCode / Claude Code / Codex / Otro.
- Salida por proyecto: codigo fuente PS2 + evidencia + ISO/ELF.

## Ejecutar
```bash
python app.py
```

## Nota
MVP asistido por evidencia. No promete port automatico perfecto de cualquier ROM. Usa solo ROMs legales.
