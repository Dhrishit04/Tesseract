// Slash commands for the chat box: plugin commands and MCP prompts.

import { sidecarJson } from "../lib/sidecar";

export interface SlashCommand {
  name: string;
  description: string;
  argument_hint: string;
  source: string;
}

export async function listCommands(): Promise<SlashCommand[]> {
  return (await sidecarJson<{ commands: SlashCommand[] }>("/commands")).commands;
}

/** Commands matching what's typed so far ("/ti" → names containing "ti"); none once arguments start. */
export function matchCommands(commands: SlashCommand[], draft: string): SlashCommand[] {
  const match = /^\/(\S*)$/.exec(draft);
  if (!match) return [];
  const typed = match[1].toLowerCase();
  return commands.filter((command) => command.name.toLowerCase().includes(typed)).slice(0, 8);
}
