// What Tesseract remembers about the owner (stored by the sidecar).

import { sidecarJson } from "../lib/sidecar";

export interface Memory {
  id: string;
  text: string;
  source: string;
  created_at: number;
  last_used_at: number;
}

export async function listMemories(query = ""): Promise<Memory[]> {
  return (await sidecarJson<{ memories: Memory[] }>(`/memories?q=${encodeURIComponent(query)}`)).memories;
}

export async function editMemory(id: string, text: string): Promise<Memory> {
  return sidecarJson<Memory>(`/memories/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ text }) });
}

export async function forgetMemory(id: string): Promise<void> {
  await sidecarJson(`/memories/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function forgetEverything(): Promise<void> {
  await sidecarJson("/memories", { method: "DELETE" });
}
