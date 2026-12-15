import { FormEvent, useState } from "react";
import { errorMessage, isTauri } from "../../lib/sidecar";
import { backUp, restore } from "../../services/maintenance";
import { SettingsSection, TextField } from "../fields";

type Status = { kind: "idle" | "busy" | "done" | "error"; text?: string };

async function choosePath(saving: boolean): Promise<string | null> {
  const dialog = await import("@tauri-apps/plugin-dialog");
  const filters = [{ name: "Tesseract backup", extensions: ["zip"] }];
  const picked = saving
    ? await dialog.save({ defaultPath: `tesseract-backup-${new Date().toISOString().slice(0, 10)}.zip`, filters })
    : await dialog.open({ multiple: false, filters });
  return typeof picked === "string" ? picked : null;
}

/** Settings → Backup: everything in ~/.tesseract, with secrets locked by a password you choose. */
export function BackupSection() {
  const [path, setPath] = useState("");
  const [password, setPassword] = useState("");
  const [confirmRestore, setConfirmRestore] = useState(false);
  const [status, setStatus] = useState<Status>({ kind: "idle" });

  const run = async (action: () => Promise<string>) => {
    setStatus({ kind: "busy" });
    try {
      setStatus({ kind: "done", text: await action() });
      setPassword("");
    } catch (error) {
      setStatus({ kind: "error", text: errorMessage(error) });
    }
  };

  const pick = async (saving: boolean) => {
    const picked = await choosePath(saving).catch(() => null);
    if (picked) setPath(picked);
  };

  const submitBackup = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => `Backed up to ${(await backUp(path, password)).path}.`);
  };

  const ready = path.trim() && password.length >= 8 && status.kind !== "busy";

  return (
    <SettingsSection
      id="backup"
      title="Backup"
      description="Save your chats, memories, settings, extensions and signed-in accounts to one file, and bring them back here or on a new computer. Voice models download again."
    >
      <form onSubmit={submitBackup}>
        <TextField label="Backup file" value={path} onChange={setPath} placeholder="C:\Users\you\Documents\tesseract-backup.zip" />
        {isTauri() && (
          <div className="button-row">
            <button type="button" className="quiet-button" onClick={() => void pick(true)}>Choose where to save</button>
            <button type="button" className="quiet-button" onClick={() => void pick(false)}>Choose a backup to restore</button>
          </div>
        )}
        <TextField
          label="Password"
          value={password}
          onChange={setPassword}
          secret
          autoComplete="new-password"
          hint="At least 8 characters. It locks your API keys and sign-ins inside the file; without it the backup can't be restored."
        />
        <div className="button-row">
          <button type="submit" className="primary-button" disabled={!ready}>Back up</button>
          <button type="button" className="secondary-button" disabled={!ready} onClick={() => setConfirmRestore(true)}>Restore</button>
        </div>
      </form>
      {confirmRestore && (
        <div className="install-confirm" role="group" aria-label="Confirm restore">
          <p>Restoring replaces your chats, memories, settings and accounts on this computer with the backup's.</p>
          <div className="button-row">
            <button
              type="button"
              className="primary-button"
              onClick={() => {
                setConfirmRestore(false);
                void run(async () => {
                  await restore(path, password);
                  return "Restored. Restart Tesseract so every part picks it up.";
                });
              }}
            >
              Replace with backup
            </button>
            <button type="button" className="quiet-button" onClick={() => setConfirmRestore(false)}>Cancel</button>
          </div>
        </div>
      )}
      <p className={`save-status save-${status.kind === "busy" ? "saving" : status.kind === "done" ? "saved" : status.kind}`} role="status" aria-live="polite">
        {status.kind === "busy" ? "Working" : status.text ?? ""}
      </p>
    </SettingsSection>
  );
}
