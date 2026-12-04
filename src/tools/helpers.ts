import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { ZodRawShape, infer as ZodInfer } from "zod";
import { AdapterUnavailableError, installHintFor } from "../adapters/registry.js";
import { PathSecurityError } from "../security/paths.js";
import { fail, ok, ToolPayload } from "../core/evidence.js";
import { withToolLog } from "../logger.js";

export type ToolResult = ToolPayload | unknown;

export function errorCode(error: unknown): string {
  if (error instanceof AdapterUnavailableError) return "dependency_missing";
  if (error instanceof PathSecurityError) return "path_denied";
  if (error instanceof Error && /ENOENT/.test(error.message)) return "file_not_found";
  if (error instanceof Error && /Unrecognized N64 ROM magic|Missing ELF magic|Unsupported ELF|Invalid ELF|ELF .*exceeds|ELF .*truncated|too small/.test(error.message)) {
    return "invalid_binary";
  }
  return "tool_error";
}

export function registerTool<Shape extends ZodRawShape>(
  server: McpServer,
  name: string,
  description: string,
  inputSchema: Shape,
  handler: (args: { [K in keyof Shape]: ZodInfer<Shape[K]> }) => Promise<ToolResult> | ToolResult
): void {
  (server as any).registerTool(
    name,
    { description, inputSchema },
    async (args: any) => {
      try {
        const result = await withToolLog(name, async () => handler(args as never));
        const payload = isPayload(result) ? result : ok(result);
        return {
          content: [{ type: "text" as const, text: JSON.stringify(payload, null, 2) }],
          isError: payload.ok === false
        };
      } catch (error) {
        const install = error instanceof AdapterUnavailableError ? installHintFor(error.adapterId) : undefined;
        const payload = fail(
          errorCode(error),
          error instanceof Error ? error.message : String(error),
          error instanceof AdapterUnavailableError
            ? `⚠ FALTAN HERRAMIENTAS NECESARIAS\n\nHerramienta faltante: ${error.adapterId}\n\nInstalar automaticamente:\n- MCP: llama retrace_install_tools con {"confirm":true,"tools":["${error.adapterId}"]}\n- CLI: npx -y @anthoo582/retrace-mcp install-tools\n- Comando directo: ${install?.command ?? "npx -y @anthoo582/retrace-mcp install-tools"}\n\nTambien puedes colocar el binario en tools/bin/ dentro del repo.`
            : undefined,
          install
            ? {
                missingTool: error instanceof AdapterUnavailableError ? error.adapterId : undefined,
                install,
                autoInstallTool: "retrace_install_tools",
                autoInstallExample: { name: "retrace_install_tools", arguments: { tools: [error instanceof AdapterUnavailableError ? error.adapterId : ""], confirm: true } }
              }
            : undefined
        );
        return {
          content: [{ type: "text" as const, text: JSON.stringify(payload, null, 2) }],
          isError: true
        };
      }
    }
  );
}

function isPayload(value: unknown): value is ToolPayload {
  return Boolean(value) && typeof value === "object" && typeof (value as { ok?: unknown }).ok === "boolean";
}

export function parseAddress(value: string | number | undefined): number {
  if (value === undefined) return 0;
  if (typeof value === "number") return value >>> 0;
  const trimmed = value.trim();
  if (/^0x[0-9a-f]+$/i.test(trimmed)) return Number.parseInt(trimmed.slice(2), 16) >>> 0;
  if (/^[0-9a-f]{8}$/i.test(trimmed)) return Number.parseInt(trimmed, 16) >>> 0;
  if (/^\d+$/.test(trimmed)) return Number.parseInt(trimmed, 10) >>> 0;
  throw new Error(`Invalid address: ${value}. Use hex (0x80000400) or decimal.`);
}

export function parseArch(value: string | undefined): "r4300i" | "r5900" | "r5900-mmi" | "mips32" | "mips64" | "mips3" {
  const allowed = ["r4300i", "r5900", "r5900-mmi", "mips32", "mips64", "mips3"] as const;
  if (!value) return "r5900";
  const normalized = value.toLowerCase() as (typeof allowed)[number];
  if (!allowed.includes(normalized)) {
    throw new Error(`Unsupported architecture '${value}'. Use: ${allowed.join(", ")}. N64 = r4300i, PS2 = r5900.`);
  }
  return normalized;
}

