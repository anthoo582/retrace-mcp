# N64 -> PS2 AI Playbook (porting realista)

purpose: Playbook paso a paso para que una IA porte un ROM N64 a PS2 con evidencia, usando Retrace MCP, toolchains externas y validacion runtime.

## Regla de oro
- No existe "port magico" automatico para cualquier ROM. Objetivo: pipeline reproducible, incremental, con evidencia.
- Nunca marcar "portado" sin boot + pruebas runtime.
- No usar ROM/BIOS/assets sin derecho legal.

## Flujo recomendado (usar tools MCP)
1. `retrace_probe` -> ver tools disponibles.
2. `port_n64_to_ps2_readiness` `{romPath}` -> formato, entrypoint, regiones, faltantes, plan.
3. Si faltan tools: `retrace_install_tools` `{tools:["porting"], confirm:true}`.
4. `rom_inspect` + `rom_find_code_regions`.
5. Desensamble inicial: `mips_disassemble` (arch `r4300i`, endian big, entrypoint).
6. Analisis por funcion: `mips_analyze_function` / `mips_reconstruct_function`.
7. Estructura proyecto: `project_autopilot` o `generate_ps2_project` / `create_ps2_project`.
8. Port por subsistema (no por binario completo):
   - CPU/logica: recompilar/reconstruir funciones MIPS (N64Recomp/m2c/manual).
   - RSP microcode: identificar y portar/reimplementar (RSPRecomp/VU0/VU1/IOP segun caso).
   - Graficos RDP -> GS/GIF/VU (renderer PS2).
   - Audio N64 -> AUDSRV/ADPCM PS2.
   - Input/timers/DMA/memoria -> PS2SDK.
9. Build: `build_ps2` (o toolchain `mips64r5900el-ps2-elf-gcc`).
10. Runtime: `run_pcsx2` / trazas PINE; capturar evidencia.
11. Registrar solo confirmados: `equivalence_record`.

## Mapa tecnico N64 -> PS2
- CPU: R4300i MIPS III BE -> EE R5900 MIPS III+MMI LE (diferente ABI/endianness/runtime).
- Graficos: RDP display lists/microcode -> GS + GIF (+VU). No equivalente 1:1.
- RSP: tareas audio/gfx -> VU0/VU1/IOP o reimplementacion.
- Memoria: KSEG0/KSEG1/RDRAM layout -> EE/IOP RAM + DMA.
- Audio: ABI/audio N64 -> AUDSRV/SPU2 pipeline.
- Input: N64 pad -> libpad PS2.
- Timing: VI/contador -> VSync/timers PS2.

## Estrategia que funciona
- Empezar por boot/logo/menu (slice vertical).
- Una funcion/subsistema a la vez.
- Mantener tabla de simbolos, hashes, offsets, estado por funcion.
- Usar `binary_translate` solo para palabras MIPS y como ayuda de revision (no ejecutable final).

## Artefactos obligatorios
- hashes ROM, mapa de segmentos, lista funciones, logs build/run, reporte evidencia.
- proyecto PS2 compilable (aunque tenga stubs).

## Cuando bloquear
- Falta toolchain/BIOS/emulador: reportar faltante + instalar.
- Opcode/periferico no soportado: marcar manual_review/unsupported, no ejecutar.
