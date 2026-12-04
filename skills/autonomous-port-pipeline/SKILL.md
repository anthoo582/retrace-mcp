# Autonomous N64  PS2 port pipeline

Use this skill when the user asks to port an authorized N64 game to PS2 and leave a
reproducible source tree plus a bootable ISO/ELF evidence trail.

## Required workflow

1. Call `retrace_probe` and `port_n64_to_ps2_readiness` (romPath). If tools missing, call `retrace_install_tools` with `{tools:["porting"], confirm:true}`.
2. Call `project_intake`/`rom_validate` and record hashes/format/entrypoint.
3. Analyze: `rom_find_code_regions`, `mips_disassemble` (r4300i BE), `mips_analyze_function`, `repo_*`, `graph_*`.
4. Plan: `port_project_plan` (n64->ps2). Split work by subsystem (CPU, RSP, RDP->GS, audio, input, DMA/memory, timing).
5. Generate project: `generate_ps2_project` / `create_ps2_project`. Preserve generated C/C++, headers, symbols, variable maps, runtime sources, build files, logs, hashes and evidence manifest.
6. Build: `build_ps2`. Package only when source+artifacts exist (`port_source_manifest` / packaging tools as available).
7. Validate: `run_pcsx2` / PINE traces / hardware checks. Capture boot, input, frames, audio, memory/perf evidence.
8. Mark validated only from observed evidence. Compiler exit != working game.

## Safety and honesty

- Operate only on ROMs/BIOS/assets supplied by the user and authorized for analysis. Never download/embed/redistribute.
- Write operations require write policy and explicit confirmation.
- If an adapter/BIOS/profile/symbol map/runtime backend is unavailable, return `dependency_missing` or precise blocked stage; never synthesize output.
- Keep original inputs immutable and record SHA-256 hashes for every artifact.
