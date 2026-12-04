# N64 -> PS2 Subsystem Map

purpose: Mapa practico de subsistemas N64 a PS2 para decidir reemplazos (CPU, RSP, RDP, audio, input, memoria, timing) durante un port.

## CPU / Codigo
- N64: VR4300i (MIPS III), big-endian, KSEG0/KSEG1.
- PS2: EE R5900 (MIPS III+MMI), little-endian, VU0/VU1 coprocs.
- Accion: recompilar/reconstruir funciones; revisar ABI, stack, 64-bit ops, endianness, COP0/1.

## Graficos
- N64: RDP + display lists + microcode; formatos textura CI/I4/IA/RGBA/TLUT.
- PS2: GS + GIF packets; VRAM/CLUT gestion manual; VU para transform/lighting opcional.
- Accion: traducir assets + implementar renderer PS2 equivalente (no 1:1).

## RSP (critico)
- N64: RSP microcode (gSP/gDP/audio tasks).
- PS2: no hay RSP; usar VU1/VU0/EE/IOP segun tarea.
- Accion: identificar microcode/tareas; reimplementar o usar recompilacion de microcode donde aplique.

## Audio
- N64: audio lib/microcode, secuencias/samples.
- PS2: SPU2 + AUDSRV/ps2sdk audio; ADPCM.
- Accion: convertir assets y reimplementar driver de audio.

## Input
- N64: controller pak/rumble/buttons/analog.
- PS2: libpad (+mtap/rumble opcional).
- Accion: mapear controles y deadzones.

## Memoria / DMA / Timing
- N64: RDRAM + PI/SI/VI/AI/DP regs, DMA.
- PS2: EE RAM/IOP RAM/scratchpad, DMA channels, GS VSync timers.
- Accion: reemplazar accesos MMIO por APIs PS2SDK/runtime propio.

## Orden recomendado
1. Boot + logging
2. Assets basicos
3. Render minimo
4. Input
5. Audio
6. Gameplay loop
7. Perf/bugs

## Evidencia minima por subsistema
- build OK
- boot OK
- test observable (frame/input/audio) + log/hash
