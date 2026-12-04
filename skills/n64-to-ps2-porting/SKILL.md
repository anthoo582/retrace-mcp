# n64-to-ps2-porting
purpose: Orchestrate an evidence-driven Nintendo 64 to PlayStation 2 port with safe binary translation, ABI review, runtime replacement and reproducible validation.

## Objetivo

Portear N64 -> PS2 por etapas verificables. No hay conversion automatica total de periféricos, RDP/RSP, audio, timing o lógica de juego.

## Flujo obligatorio (MCP)

1. `retrace_probe`.
2. `port_n64_to_ps2_readiness` con `romPath` (primer paso recomendado).
3. Si faltan tools: `retrace_install_tools` `{ "tools":["porting"], "confirm": true }`.
4. `port_project_plan` `{sourcePlatform:"n64", targetPlatform:"ps2"}`.
5. Inventariar ROM/símbolos/secciones/strings/assets/hashes (`rom_inspect`, `rom_find_code_regions`, `repo_*`).
6. Desensamblar y analizar (`mips_disassemble`, `mips_analyze_function`, `mips_reconstruct_function`) con arch `r4300i`.
7. Usar `binary_translate` solo para palabras MIPS comunes (endian/encoding). Si rechaza COP0/COP1/COP2/MMI/VU/periféricos: revisión manual.
8. Adaptar ABI, memoria, DMA, scheduler, RDP->GS, RSP->VU0/VU1/IOP, audio, input, timers en código/proyecto PS2.
9. Validar con `port_validate_translation`, build limpio (`build_ps2`), trazas/emulador (`run_pcsx2`) y pruebas.
10. Registrar equivalencias confirmadas con `equivalence_record` (solo con evidencia).

## Checklist N64 -> PS2

- CPU: R4300i (MIPS III, big-endian) -> R5900 (MIPS III+MMI, little-endian).
- Datos/structs: revisar endianness, alineacion y tamaños.
- Memoria: KSEG0/KSEG1/RDRAM/segmentos -> layout EE/IOP.
- Graficos: RDP display lists/microcode -> GS/GIF/VU (renderer PS2).
- RSP: microcode tasks -> VU0/VU1/IOP o reimplementacion.
- Audio: driver/formato N64 -> AUDSRV/ADPCM PS2.
- Input: N64 pad -> libpad.
- Timing: VI/contadores -> VSync/timers.
- Toolchain: PS2SDK (`mips64r5900el-ps2-elf-gcc`).

## Limites (honestos)

- Round-trip exacto = preservacion de encoding/endian, NO equivalencia semantica.
- Branches/jumps/relocs/ABI/periféricos/runtime requieren trabajo real.
- No sobrescribir originales; escrituras solo con `RETRACE_ALLOW_WRITE=1` y `apply=true`.
- Sin dependencia: devolver `dependency_missing`/`UNSUPPORTED`, nunca simular.
