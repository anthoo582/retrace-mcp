import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { ok } from "../core/evidence.js";
import { writeFileGuarded, resolveInWorkspace, readFileCapped } from "../security/paths.js";
import { registerTool } from "./helpers.js";
import { buildPortPlan, translateMipsBinary, validateTranslation } from "../port/porting.js";
import { detectRomFormat, normalizeToBigEndian, parseHeader, findCodeRegions, extractAsciiStrings } from "../parsers/n64rom.js";
import { detectAdapters } from "../adapters/registry.js";

const platform = z.enum(["n64", "ps2"]);

export function registerPortTools(server: McpServer): void {
  registerTool(server, "port_project_plan", "Build an evidence-driven N64/PS2 porting plan with ISA, ABI, runtime, asset and validation gates.", {
    sourcePlatform: platform,
    targetPlatform: platform
  }, async ({ sourcePlatform, targetPlatform }) => ok(buildPortPlan(sourcePlatform, targetPlatform)));

  registerTool(server, "port_n64_to_ps2_readiness", "Analiza un ROM N64 y genera un reporte de readiness para port a PS2: formato, entrypoint, regiones de codigo, herramientas faltantes, riesgos y siguientes pasos concretos.", {
    romPath: z.string().describe("Ruta al ROM N64 (.z64/.v64/.n64) dentro del workspace"),
    scanBytes: z.number().optional().describe("Bytes maximos a escanear para regiones de codigo (default 4MB)")
  }, async ({ romPath, scanBytes }) => {
    const fullPath = resolveInWorkspace(romPath);
    const head = await readFileCapped(fullPath, 0, 0x1000);
    const format = detectRomFormat(head);
    const header = parseHeader(normalizeToBigEndian(head, format.byteOrder));
    const scanLimit = scanBytes ?? 4 * 1024 * 1024;
    const scanBuf = await readFileCapped(fullPath, 0, scanLimit);
    const normalizedScan = normalizeToBigEndian(scanBuf, format.byteOrder);
    const regions = findCodeRegions(normalizedScan);
    const strings = extractAsciiStrings(normalizedScan.subarray(0, Math.min(normalizedScan.length, 2 * 1024 * 1024)), 6).slice(0, 40);

    const adapters = await detectAdapters();
    const needed = ["python", "capstone", "git", "make", "ps2-gcc", "ps2-objdump", "pcsx2", "objcopy", "radare2", "ghidra"];
    const toolStatus = adapters.filter((a) => needed.includes(a.id)).map((a) => ({ id: a.id, available: a.available, purpose: a.purpose, install: a.install ?? null, command: a.command }));
    const missing = toolStatus.filter((t) => !t.available);

    const plan = buildPortPlan("n64", "ps2");
    const nextSteps = [
      { step: 1, tool: "rom_inspect", why: "Confirmar header/entrypoint/checksum del ROM." },
      { step: 2, tool: "rom_find_code_regions", why: "Ubicar regiones de codigo MIPS para desensamble." },
      { step: 3, tool: "mips_disassemble", why: `Desensamblar desde entrypoint ${header.entryPoint} (R4300i, big-endian).` },
      { step: 4, tool: "project_autopilot", why: "Generar estado/plan de trabajo por ROM (scaffold de analisis/port)." },
      { step: 5, tool: "port_project_plan", why: "Ver checklist completo N64->PS2 (RDP/RSP/audio/IO/memoria)." },
      { step: 6, tool: "retrace_install_tools", why: "Instalar herramientas faltantes automaticamente (confirm=true)." },
      { step: 7, tool: "generate_ps2_project/create_ps2_project", why: "Crear base de proyecto PS2 cuando haya funciones/datos identificados." },
      { step: 8, tool: "build_ps2/run_pcsx2", why: "Compilar y validar boot en emulador (solo evidencia runtime cuenta)." }
    ];

    return ok({
      rom: { path: romPath, format, header },
      scan: { bytesScanned: normalizedScan.length, codeRegionsFound: regions.length, regions: regions.slice(0, 30), sampleStrings: strings },
      porting: {
        target: "ps2",
        recommendedArch: "r4300i",
        endian: "big",
        entryPoint: header.entryPoint,
        notes: [
          "N64 ROM normalmente es MIPS R4300i big-endian.",
          "Port real requiere reimplementacion/recompilacion por subsistema; no hay copia binaria directa N64->PS2."
        ]
      },
      tools: { requiredForPorting: toolStatus, missing, missingCount: missing.length },
      installBanner: missing.length > 0 ? {
        message: "⚠ FALTAN HERRAMIENTAS PARA PORTEO N64->PS2",
        autoInstall: { tool: "retrace_install_tools", args: { tools: missing.map((m) => m.id), confirm: true } },
        cli: "npx -y @anthoo582/retrace-mcp install-tools"
      } : null,
      plan,
      nextSteps,
      limitations: [
        "Readiness basado en inspeccion estatica del ROM; no prueba ejecutabilidad ni completitud de assets.",
        "Sin toolchain PS2/emulador no se puede validar build/boot."
      ]
    });
  });

  registerTool(server, "binary_translate", "Translate encoding-preserving MIPS words between N64 and PS2 endian representations. Refuses console-specific instructions unless explicitly allowed.", {
    hex: z.string().describe("MIPS instruction words as hexadecimal bytes"),
    sourcePlatform: platform,
    targetPlatform: platform,
    allowUnsupported: z.boolean().optional().describe("Emit a review-only artifact despite unsupported words"),
    outputPath: z.string().optional().describe("Optional workspace path for a generated .bin artifact"),
    apply: z.boolean().optional().describe("Must be true plus RETRACE_ALLOW_WRITE=1 to write outputPath")
  }, async ({ hex, sourcePlatform, targetPlatform, allowUnsupported, outputPath, apply }) => {
    const clean = hex.replace(/\s+/g, "");
    if (!/^[0-9a-f]*$/i.test(clean) || clean.length % 2 !== 0) throw new Error("hex must contain an even number of hexadecimal digits.");
    const report = translateMipsBinary(Buffer.from(clean, "hex"), { sourcePlatform, targetPlatform, allowUnsupported });
    let written = false;
    if (outputPath) {
      const fullPath = resolveInWorkspace(outputPath, false);
      const result = await writeFileGuarded(fullPath, Buffer.from(report.translatedHex, "hex"), apply === true);
      written = result.written;
    }
    return ok({ ...report, written });
  });

  registerTool(server, "port_validate_translation", "Validate that a supported N64/PS2 encoding translation round-trips exactly; this is not a semantic equivalence proof.", {
    hex: z.string(),
    sourcePlatform: platform,
    targetPlatform: platform
  }, async ({ hex, sourcePlatform, targetPlatform }) => ok(validateTranslation(hex, sourcePlatform, targetPlatform)));
}
