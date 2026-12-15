import { useEffect, useRef, useState } from "react";
import { isTauri, sidecarJson } from "../lib/sidecar";

interface Notice {
  id: number;
  kind: "calendar" | "reminder" | "mail";
  text: string;
}

const POLL_MS = 60_000;
const SHOW_MS = 30_000;

async function notifyDesktop(text: string) {
  const { isPermissionGranted, requestPermission, sendNotification } = await import("@tauri-apps/plugin-notification");
  if ((await isPermissionGranted()) || (await requestPermission()) === "granted") sendNotification({ title: "Tesseract", body: text });
}

/** Check-ins from the sidecar: shown in the window, and as a desktop notification when it's hidden in the tray. */
export function CheckInNotices({ online }: Readonly<{ online: boolean }>) {
  const [shown, setShown] = useState<Notice[]>([]);
  const last = useRef<number | null>(null);

  useEffect(() => {
    if (!online) return;
    let stopped = false;
    const poll = async () => {
      try {
        const { notices } = await sidecarJson<{ notices: Notice[] }>(`/checkins?after=${last.current ?? 0}`);
        if (stopped || !notices.length) return;
        const fresh = last.current === null ? [] : notices; // notices from before this window opened are old news
        last.current = notices[notices.length - 1].id;
        if (!fresh.length) return;
        setShown((current) => [...current, ...fresh].slice(-3));
        fresh.forEach((notice) => window.setTimeout(() => setShown((current) => current.filter((n) => n.id !== notice.id)), SHOW_MS));
        if (isTauri() && document.visibilityState !== "visible") fresh.forEach((notice) => void notifyDesktop(notice.text).catch(() => undefined));
      } catch {
        // the sidecar status indicator already says when it's unreachable
      } finally {
        if (last.current === null) last.current = 0;
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [online]);

  if (!shown.length) return null;
  return (
    <ul className="checkin-notices" aria-live="polite" aria-label="Check-ins">
      {shown.map((notice) => (
        <li key={notice.id} className={`checkin-notice checkin-${notice.kind}`}>
          <span>{notice.text}</span>
          <button type="button" className="quiet-button" aria-label="Dismiss" onClick={() => setShown((current) => current.filter((n) => n.id !== notice.id))}>×</button>
        </li>
      ))}
    </ul>
  );
}
