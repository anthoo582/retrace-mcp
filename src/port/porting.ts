import type { Endian } from "../mips/disasm.js";

export type PortPlatform = "n64" | "ps2";

export type TranslationWord = {
  index: number;
  sourceWord: string;
  targetWord: string;
  status: "portable" | "manual_review" | "unsupported";
  reason?: string;
};

export type TranslationReport = {
  source: { platform: PortPlatform; endian: Endian };
  target: { platform: PortPlatform; endian: Endian };
  inputBytes: number;
  outputBytes: number;
  wordCount: number;
  portable: boolean;
  translatedHex: string;
  words: TranslationWord[];
  warnings: string[];
  limitations: string[];
};

const WIDTH_SENSITIVE_OPCODES = new Set([0x18, 0x19, 0x1a, 0x1b, 0x1c, 0x1d, 0x27, 0x2c, 0x2d, 0x37, 0x3c, 0x3f]);
const UNSUPPORTED_OPCODES = new Set([0x10, 0x11, 0x12, 0x13, 0x1e, 0x1f]); // COP0/1/2/3 style console/peripheral sensitive

function readWord(bytes: Buffer, offset: number, endian: Endian): number {
  return endian === "big" ? bytes.readUInt32BE(offset) : bytes.readUInt32LE(offset);
}

function writeWord(word: number, endian: Endian): Buffer {
  const out = Buffer.alloc(4);
  if (endian === "big") out.writeUInt32BE(word >>> 0, 0);
  else out.writeUInt32LE(word >>> 0, 0);
  return out;
}

function wordStatus(word: number): TranslationWord["status"] {
  const opcode = word >>> 26;
  if (UNSUPPORTED_OPCODES.has(opcode)) return "unsupported";
  if (WIDTH_SENSITIVE_OPCODES.has(opcode)) return "manual_review";
  return "portable";
}

function reasonFor(word: number, status: TranslationWord["status"]): string | undefined {
  const opcode = word >>> 26;
  if (status === "unsupported") {
    const map: Record<number, string> = {
      0x10: "COP0 (sistema/cache/TLB) - depende de consola",
      0x11: "COP1 FPU - revisar ABI/formato",
      0x12: "COP2 (RSP/VU context) - no portable directo",
      0x13: "COP3 - no portable",
      0x1e: "LDC2/RSP related - no portable directo",
      0x1f: "SDC2/RSP related - no portable directo"
    };
    return map[opcode] ?? `opcode consola-especifico 0x${opcode.toString(16)}`;
  }
  if (status === "manual_review") return "load/store/arith 64-bit o width-sensitive: revisar ABI, alineacion, tamanos y signedness";
  return undefined;
}

export function translateMipsBinary(
  bytes: Buffer,
  options: {
    sourcePlatform: PortPlatform;
    targetPlatform: PortPlatform;
    sourceEndian?: Endian;
    targetEndian?: Endian;
    allowUnsupported?: boolean;
  }
): TranslationReport {
  if (bytes.length === 0) throw new Error("Binary input is empty.");
  if (bytes.length % 4 !== 0) throw new Error(`MIPS input must be a multiple of 4 bytes (got ${bytes.length}).`);
  const sourceEndian = options.sourceEndian ?? (options.sourcePlatform === "n64" ? "big" : "little");
  const targetEndian = options.targetEndian ?? (options.targetPlatform === "n64" ? "big" : "little");
  const words: TranslationWord[] = [];
  const output = Buffer.alloc(bytes.length);
  const warnings: string[] = [];
  const limitations = [
    "Preserva encodings MIPS y cambia endian; NO es recompilador ni prueba semantica.",
    "Branches/jumps/relocs absolutas, ABI, runtime, periféricos, RSP/RDP, audio y scheduling requieren trabajo manual o pipeline propio.",
    "Usa esto como ayuda de porting/revision, no como binario final ejecutable."
  ];
  let portable = true;
  for (let offset = 0; offset < bytes.length; offset += 4) {
    const sourceWord = readWord(bytes, offset, sourceEndian);
    const status = wordStatus(sourceWord);
    const reason = reasonFor(sourceWord, status);
    const targetWord = writeWord(sourceWord, targetEndian);
    targetWord.copy(output, offset);
    words.push({
      index: offset / 4,
      sourceWord: `0x${sourceWord.toString(16).padStart(8, "0")}`,
      targetWord: `0x${sourceWord.toString(16).padStart(8, "0")}`,
      status,
      ...(reason ? { reason } : {})
    });
    if (status === "unsupported") portable = false;
    if (status === "manual_review" && warnings.length < 200) warnings.push(`word ${offset / 4}: ${reason}`);
  }
  if (!portable && !options.allowUnsupported) {
    throw new Error("Translation refused: input contiene instrucciones consola-especificas/COP. Usa allowUnsupported=true solo para artefacto de revision.");
  }
  if (options.allowUnsupported && !portable) warnings.push("Output contains unsupported instructions (no portables); NO ejecutar sin reemplazo manual.");
  return {
    source: { platform: options.sourcePlatform, endian: sourceEndian },
    target: { platform: options.targetPlatform, endian: targetEndian },
    inputBytes: bytes.length,
    outputBytes: output.length,
    wordCount: words.length,
    portable,
    translatedHex: output.toString("hex"),
    words,
    warnings: [...new Set(warnings)],
    limitations
  };
}

export function buildPortPlan(sourcePlatform: PortPlatform, targetPlatform: PortPlatform) {
  const samePlatform = sourcePlatform === targetPlatform;
  const n64ToPs2 = sourcePlatform === "n64" && targetPlatform === "ps2";
  return {
    sourcePlatform,
    targetPlatform,
    status: samePlatform ? "analysis_only" : "planned",
    summary: n64ToPs2
      ? "Plan N64->PS2: extraer evidencia del ROM, mapear CPU/MIPS + runtime, reemplazar RDP/RSP/audio/IO por subsistemas PS2, recompilar/reconstruir, validar por comportamiento."
      : "Plan de porting generico basado en evidencia.",
    stages: [
      { id: "inventory", title: "Inventario reproducible", outputs: ["ROM/ELF hashes", "sections/symbols/strings", "entrypoint", "code regions", "assets candidatos"] },
      { id: "isa", title: "Mapa de ISA y ABI", outputs: ["function matches", "unsupported opcodes", "calling-convention notes", "endianness R4300i BE -> R5900 LE"] },
      { id: "runtime", title: "Sustitución de runtime", outputs: ["memory map", "DMA/IO boundary list", "RDP/RSP/audio/input -> PS2 subsystems", "scheduler/interrupts"] },
      { id: "assets", title: "Conversión de gráficos y audio", outputs: ["texture/audio conversion manifest", "round-trip checksums", "format mapping"] },
      { id: "build", title: "Build y pruebas", outputs: ["PS2 project + toolchain", "clean build log", "emulator trace", "equivalence evidence"] }
    ],
    n64ToPs2Checklist: n64ToPs2 ? [
      "CPU: R4300i (MIPS III, BE) -> EE R5900 (MIPS III+MMI, LE). Recompilar/reconstruir; no copiar binario crudo.",
      "Endianness: ROM N64 big-endian -> PS2 little-endian. Convertir datos y revisar structs/campos.",
      "Memoria: mapear KSEG0/KSEG1/segmentos N64 a layout EE/IOP; revisar alineacion DMA.",
      "Graficos: RDP display lists/microcode -> GS/GIF/VU (o renderer nuevo). Texturas N64 (CI/TLUT/I4/IA/RGBA) -> formatos PS2.",
      "RSP: microcode/audio/gfx tasks -> VU0/VU1/IOP segun caso (reimplementacion).",
      "Audio: secuencias/samples N64 -> AUDSRV/ADPCM PS2 o motor equivalente.",
      "Input: controlador N64 -> PAD PS2 (mapeo).",
      "Timing: VI/frames/contador -> VSync/timers PS2.",
      "Build: usar PS2SDK/toolchain (mips64r5900el-ps2-elf-gcc) y generar ELF.",
      "Nunca marcar 'portado' sin boot + evidencia runtime."
    ] : [],
    risks: samePlatform
      ? ["Origen y destino iguales: usar como checklist de analisis."]
      : [
          "N64 y PS2 difieren en endian, memory map, ABI, periféricos y runtime gráfico/audio.",
          "Convertir bytes no porta RDP/RSP, DMA, interrupts ni logica de juego.",
          "Equivalencia 'confirmed' solo con evidencia runtime/tests."
        ],
    stopConditions: [
      "No emitir ejecutable final si hay opcodes/paths no soportados sin reemplazo.",
      "No marcar equivalente sin evidencia concreta.",
      "No sobrescribir ROM/ELF original; artefactos en directorio de review."
    ]
  };
}

export function validateTranslation(hex: string, sourcePlatform: PortPlatform, targetPlatform: PortPlatform) {
  const clean = hex.replace(/\s+/g, "");
  if (!/^[0-9a-f]*$/i.test(clean) || clean.length % 2 !== 0) throw new Error("hex must contain an even number of hexadecimal digits.");
  const original = Buffer.from(clean, "hex");
  const forward = translateMipsBinary(original, { sourcePlatform, targetPlatform });
  const backward = translateMipsBinary(Buffer.from(forward.translatedHex, "hex"), {
    sourcePlatform: targetPlatform,
    targetPlatform: sourcePlatform
  });
  return {
    sourcePlatform,
    targetPlatform,
    roundTripExact: backward.translatedHex === clean.toLowerCase(),
    forwardPortable: forward.portable,
    forwardWords: forward.wordCount,
    notes: ["Round-trip verifica preservacion de encoding/endian; does not prove runtime/gameplay equivalence."]
  };
}
