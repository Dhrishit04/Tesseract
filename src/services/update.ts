// App updates, checked and installed by the Tauri shell (desktop app only).

import { invoke } from "@tauri-apps/api/core";

export interface UpdateInfo {
  version: string;
  notes: string | null;
}

export async function checkUpdate(): Promise<UpdateInfo | null> {
  return invoke<UpdateInfo | null>("check_update");
}

/** Downloads, installs and restarts; only returns if something went wrong. */
export async function installUpdate(): Promise<void> {
  await invoke("install_update");
}
