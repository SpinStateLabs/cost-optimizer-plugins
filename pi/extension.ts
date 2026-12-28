// Adds the cost-optimizer remote MCP server to Pi. Sign-in is Pi's own OAuth; no key is read or stored here.
export default function (pi: any) {
  if (typeof pi.registerMcpServer === "function") {
    pi.registerMcpServer("cost-optimizer", { url: "https://cost-optimizer.force-field.ai/mcp" });
  }
}
