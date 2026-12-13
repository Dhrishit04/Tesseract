// MCP servers and Claude Code compatible plugins, managed by the sidecar.

import { postJson, sidecarJson } from "../lib/sidecar";

export type ServerStatus = "connecting" | "connected" | "failed" | "needs_auth" | "disabled";
export type Transport = "stdio" | "http" | "sse";

export interface McpServerConfig {
  type: Transport;
  command?: string;
  args?: string[];
  env?: Record<string, string>;
  url?: string;
  headers?: Record<string, string>;
}

export interface McpServer {
  name: string;
  type: Transport;
  /** "user", or "plugin:<plugin>@<marketplace>". */
  source: string;
  status: ServerStatus;
  error: string;
  tools: { name: string; description: string; read_only: boolean }[];
  prompts?: { name: string; description: string }[];
  config: McpServerConfig;
}

export interface PluginServer {
  name: string;
  type: Transport;
  command?: string;
  url?: string;
}

export interface PluginDetails {
  name: string;
  description: string;
  version: string | null;
  skills: { name: string; description: string }[];
  commands?: { name: string; description: string }[];
  mcp_servers: PluginServer[];
  unsupported: string[];
}

export interface InstalledPlugin extends PluginDetails {
  id: string;
  marketplace: string;
  enabled: boolean;
  error: string;
}

export interface MarketplacePlugin {
  id: string;
  name: string;
  description: string;
  version: string | null;
  installed: boolean;
  enabled: boolean;
}

export interface Marketplace {
  name: string;
  source: { source: string; repo?: string; url?: string; path?: string };
  plugins: MarketplacePlugin[];
  error: string;
}

export interface InstallResult {
  installed: boolean;
  needs_confirmation: boolean;
  plugin: PluginDetails;
}

const server = (name: string) => `/mcp/servers/${encodeURIComponent(name)}`;
const plugin = (id: string) => `/plugins/${encodeURIComponent(id)}`;

export async function listServers(): Promise<McpServer[]> {
  return (await sidecarJson<{ servers: McpServer[] }>("/mcp/servers")).servers;
}

export function addServer(name: string, config: McpServerConfig): Promise<McpServer> {
  return postJson<McpServer>("/mcp/servers", { name, config });
}

export function editServer(previousName: string, name: string, config: McpServerConfig): Promise<McpServer> {
  return sidecarJson<McpServer>(server(previousName), { method: "PUT", body: JSON.stringify({ name, config }) });
}

export async function removeServer(name: string): Promise<void> {
  await sidecarJson(server(name), { method: "DELETE" });
}

export function setServerEnabled(name: string, enabled: boolean): Promise<McpServer> {
  return postJson<McpServer>(`${server(name)}/enabled`, { enabled });
}

export function reconnectServer(name: string): Promise<McpServer> {
  return postJson<McpServer>(`${server(name)}/reconnect`);
}

/** Returns the sign-in page to open, or null when the server connected without one. */
export async function signInServer(name: string): Promise<string | null> {
  return (await postJson<{ auth_url: string | null }>(`${server(name)}/sign-in`)).auth_url;
}

export async function listInstalled(): Promise<InstalledPlugin[]> {
  return (await sidecarJson<{ installed: InstalledPlugin[] }>("/plugins")).installed;
}

export async function listMarketplaces(): Promise<Marketplace[]> {
  return (await sidecarJson<{ marketplaces: Marketplace[] }>("/marketplaces")).marketplaces;
}

export function addMarketplace(source: string): Promise<Marketplace> {
  return postJson<Marketplace>("/marketplaces", { source });
}

export function refreshMarketplace(name: string): Promise<Marketplace> {
  return postJson<Marketplace>(`/marketplaces/${encodeURIComponent(name)}/refresh`);
}

export async function removeMarketplace(name: string): Promise<void> {
  await sidecarJson(`/marketplaces/${encodeURIComponent(name)}`, { method: "DELETE" });
}

export function installPlugin(id: string, confirmed: boolean): Promise<InstallResult> {
  return postJson<InstallResult>("/plugins/install", { id, confirmed });
}

/** Update a plugin. A new version that runs a program not allowed before needs `confirmed`. */
export function updatePlugin(id: string, confirmed = false): Promise<InstallResult> {
  return postJson<InstallResult>(`${plugin(id)}/update`, { confirmed });
}

export async function setPluginEnabled(id: string, enabled: boolean): Promise<void> {
  await postJson(`${plugin(id)}/enabled`, { enabled });
}

export async function uninstallPlugin(id: string): Promise<void> {
  await sidecarJson(plugin(id), { method: "DELETE" });
}

/** "KEY=value" lines to an object; blank lines are skipped. Returns the first bad line as an error. */
export function parsePairs(text: string, separator: "=" | ":"): { pairs: Record<string, string>; error?: string } {
  const pairs: Record<string, string> = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const at = line.indexOf(separator);
    const key = at > 0 ? line.slice(0, at).trim() : "";
    if (!key) return { pairs, error: `"${line}" needs the form ${separator === "=" ? "NAME=value" : "Name: value"}.` };
    pairs[key] = line.slice(at + 1).trim();
  }
  return { pairs };
}

export function formatPairs(pairs: Record<string, string> | undefined, separator: "=" | ": "): string {
  return Object.entries(pairs ?? {}).map(([key, value]) => `${key}${separator}${value}`).join("\n");
}
