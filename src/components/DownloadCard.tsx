import { useEffect, useState } from "react";
import { errorMessage } from "../lib/sidecar";
import { DownloadItem, listDownloads, startDownload } from "../services/downloads";

const POLL_MS = 1000;

/** A one-time download with its progress, e.g. the voice models; nothing shows once it's done. */
export function DownloadCard({ id }: Readonly<{ id: DownloadItem["id"] }>) {
  const [item, setItem] = useState<DownloadItem | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stopped = false;
    let timer = 0;
    const poll = async () => {
      try {
        const found = (await listDownloads()).find((download) => download.id === id) ?? null;
        if (stopped) return;
        setItem(found);
        if (found?.state === "downloading") timer = window.setTimeout(() => void poll(), POLL_MS);
      } catch (caught) {
        if (!stopped) setError(errorMessage(caught));
      }
    };
    void poll();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [id, item?.state === "downloading"]);

  if (error) return <p className="field-error" role="alert">Could not check the download. {error}</p>;
  if (!item || item.state === "ready") return null;

  const start = () => {
    startDownload(id).then(setItem, (caught) => setError(errorMessage(caught)));
  };

  return (
    <div className="download-card" role="group" aria-label={item.label}>
      <p className="download-title">{item.label} <span className="field-hint">{item.size}</span></p>
      {item.state === "unavailable" && <p className="field-hint">{item.error}</p>}
      {(item.state === "missing" || item.state === "failed") && (
        <>
          <p className="field-hint">Needed once before this works. Downloaded to this computer only.</p>
          {item.error && <p className="field-error" role="alert">{item.error}</p>}
          <button type="button" className="secondary-button" onClick={start}>{item.state === "failed" ? "Try again" : "Download"}</button>
        </>
      )}
      {item.state === "downloading" && (
        <>
          <progress max={100} value={item.progress ?? undefined} aria-label={`${item.label} download`} />
          <p className="field-hint" aria-live="polite">{item.detail}</p>
        </>
      )}
    </div>
  );
}
