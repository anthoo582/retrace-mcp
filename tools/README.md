# Herramientas de Retrace

Retrace busca herramientas externas en este orden:
1. `tools/bin/` (dentro de este repo)
2. `.retrace-tools/bin/` (dentro del workspace)
3. `~/.retrace/tools/bin/`
4. `PATH` del sistema

## Instalar automatico

```bash
# Desde el repo
node scripts/install-tools.mjs

# O via npx (cuando este instalado)
npx @anthoo582/retrace-mcp install-tools
```

Desde MCP (agente): llama `retrace_install_tools` con `confirm=true`.

## Manual

Descarga el binario y colocalo en `tools/bin/`.
Ejemplo Windows: `tools/bin/rz-bin.exe`, `tools/bin/N64Recomp.exe`.

Ver `tool-manifest.json` para lista y comandos.
