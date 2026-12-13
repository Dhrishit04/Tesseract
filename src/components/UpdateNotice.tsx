import { useEffect, useState } from "react";
import { errorMessage, isTauri } from "../lib/sidecar";
import { UpdateInfo, checkUpdate, installUpdate } from "../services/update";

/** Checks once per launch; when a newer version is out, offers it without getting in the way. */
export function UpdateNotice() {
  const [update, setUpdate] = useState<UpdateInfo | null>(null);
  const [state, setState] = useState<"idle" | "installing" | "dismissed">("idle");
  const [error, setError] = useState("");

  useEffect(() => {
    if (isTauri()) checkUpdate().then(setUpdate).catch(() => undefined); // offline or no release yet: say nothing
  }, []);

  if (!update || state === "dismissed") return null;

  const install = () => {
    setState("installing");
    setError("");
    installUpdate().catch((caught) => {
      setState("idle");
      setError(errorMessage(caught));
    });
  };

  return (
    <div className="update-notice" role="status">
      <span>Tesseract {update.version} is available.</span>
      {error && <span className="field-error">{error}</span>}
      <button type="button" className="primary-button" disabled={state === "installing"} onClick={install}>
        {state === "installing" ? "Updating" : "Update and restart"}
      </button>
      <button type="button" className="quiet-button" onClick={() => setState("dismissed")}>Later</button>
    </div>
  );
}
