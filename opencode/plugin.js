// OpenCode 2.x: adds the cost-optimizer remote MCP server and this package's skills. No network or file writes here.
import { readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const NAME = "cost-optimizer"
const URL_ = "https://cost-optimizer.force-field.ai/mcp"
const SKILLS = ["setup", "cost", "advise", "prompt-check", "providers"]
const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..")

export function readSkill(name) {
  const path = join(ROOT, "skills", name, "SKILL.md")
  const text = readFileSync(path, "utf8").replace(/\r\n/g, "\n")
  const [, head, body] = text.match(/^---\n([\s\S]*?)\n---\n([\s\S]*)$/)
  const description = head.match(/^description: (.*)$/m)[1]
  return { id: name, name, description, path, content: body }
}

export default {
  id: NAME,
  async setup(ctx) {
    await ctx.mcp.transform((editor) => {
      // a server of the same name in your own config is left as it is
      if (!editor.get(NAME)) editor.set(NAME, { type: "remote", url: URL_ })
    })
    await ctx.skill.transform((editor) => {
      for (const name of SKILLS) editor.add(readSkill(name))
    })
  },
}
