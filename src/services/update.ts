// App updates, checked and installed by the Tauri shell (desktop app only).

export interface UpdateInfo {
  version: string;
  notes: string | null;
}

export async function checkUpdate(): Promise<UpdateInfo | null> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<UpdateInfo | null>("check_update");
}

/** Downloads, installs and restarts; only returns if something went wrong. */
export async function installUpdate(): Promise<void> {
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("install_update");
}
