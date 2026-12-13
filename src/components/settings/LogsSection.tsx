import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../lib/sidecar";
import { LogFile, listLogs, readLog } from "../../services/maintenance";
import { SettingsSection } from "../fields";

/** Settings → Logs: the sidecar's log and each MCP server's, for when something goes wrong. */
export function LogsSection() {
  const [logs, setLogs] = useState<LogFile[] | null>(null);
  const [folder, setFolder] = useState("");
  const [selected, setSelected] = useState("");
  const [text, setText] = useState("");
  const [error, setError] = useState("");

  const show = useCallback(async (name: string) => {
    setSelected(name);
    setError("");
    try {
      const log = await readLog(name);
      setText((log.truncated ? "…\n" : "") + log.text);
    } catch (caught) {
      setError(`The log could not be read. ${errorMessage(caught)}`);
    }
  }, []);

  const load = useCallback(async () => {
    setError("");
    try {
      const listing = await listLogs();
      setLogs(listing.logs);
      setFolder(listing.folder);
      if (listing.logs[0]) await show(listing.logs[0].name);
    } catch (caught) {
      setError(`Logs could not be loaded. ${errorMessage(caught)}`);
    }
  }, [show]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <SettingsSection id="logs" title="Logs" description={`What the assistant and your MCP servers wrote while running. They are kept in ${folder || "the logs folder"}.`}>
      {error && <p className="field-error" role="alert">{error}</p>}
      {logs && logs.length === 0 && <p className="field-hint">No logs yet.</p>}
      {logs && logs.length > 0 && (
        <>
          <div className="field log-picker">
            <label className="field-label" htmlFor="log-name">Log</label>
            <select id="log-name" value={selected} onChange={(event) => void show(event.target.value)}>
              {logs.map((log) => <option key={log.name} value={log.name}>{log.name}</option>)}
            </select>
            <button type="button" className="secondary-button" onClick={() => void show(selected)}>Refresh</button>
          </div>
          <pre className="log-view" tabIndex={0} aria-label={`Contents of ${selected}`}>{text || "Empty."}</pre>
        </>
      )}
    </SettingsSection>
  );
}
