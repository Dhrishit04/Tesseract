// Logs, and backing up or restoring everything in ~/.tesseract.

import { sidecarJson } from "../lib/sidecar";

export interface LogFile {
  name: string;
  size: number;
  modified: number;
}

export async function listLogs(): Promise<{ folder: string; logs: LogFile[] }> {
  return sidecarJson("/logs");
}

export async function readLog(name: string): Promise<{ text: string; truncated: boolean }> {
  return sidecarJson(`/logs/${encodeURIComponent(name)}`);
}

export async function backUp(path: string, password: string): Promise<{ path: string; files: number }> {
  return sidecarJson("/backup", { method: "POST", body: JSON.stringify({ path, password }) });
}

export async function restore(path: string, password: string): Promise<{ files: number }> {
  return sidecarJson("/restore", { method: "POST", body: JSON.stringify({ path, password }) });
}
