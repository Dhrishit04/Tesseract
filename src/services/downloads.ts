// One-time downloads: voice models and the automation browser.

import { sidecarJson } from "../lib/sidecar";

export interface DownloadItem {
  id: "voice" | "browser";
  label: string;
  size: string;
  state: "missing" | "downloading" | "ready" | "failed" | "unavailable";
  progress: number | null;
  detail: string;
  error: string;
}

export async function listDownloads(): Promise<DownloadItem[]> {
  return (await sidecarJson<{ downloads: DownloadItem[] }>("/downloads")).downloads;
}

export async function startDownload(id: DownloadItem["id"]): Promise<DownloadItem> {
  return sidecarJson(`/downloads/${id}`, { method: "POST" });
}
