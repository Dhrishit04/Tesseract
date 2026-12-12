import { FormEvent, useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../lib/sidecar";
import { Memory, editMemory, forgetEverything, forgetMemory, listMemories } from "../../services/memory";
import { SettingsSection } from "../fields";

function MemoryRow({ memory, onChanged, onForgotten }: Readonly<{
  memory: Memory;
  onChanged: (memory: Memory) => void;
  onForgotten: (id: string) => void;
}>) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(memory.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const run = async (action: () => Promise<void>, failure: string) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (caught) {
      setError(`${failure} ${errorMessage(caught)}`);
    } finally {
      setBusy(false);
    }
  };

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!text.trim()) return;
    void run(async () => {
      onChanged(await editMemory(memory.id, text.trim()));
      setEditing(false);
    }, "Not saved.");
  };

  return (
    <li className="trusted-row memory-row">
      {editing ? (
        <form className="memory-edit" onSubmit={save}>
          <label className="visually-hidden" htmlFor={`memory-${memory.id}`}>Edit memory</label>
          <input id={`memory-${memory.id}`} value={text} maxLength={500} onChange={(event) => setText(event.target.value)} autoFocus />
          <button type="submit" className="primary-button" disabled={busy || !text.trim()}>Save</button>
          <button type="button" className="quiet-button" onClick={() => { setText(memory.text); setEditing(false); }}>Cancel</button>
        </form>
      ) : (
        <>
          <span>{memory.text}</span>
          <span className="memory-actions">
            <button type="button" className="quiet-button" aria-label={`Edit ${memory.text}`} onClick={() => setEditing(true)}>Edit</button>
            <button
              type="button"
              className="secondary-button"
              aria-label={`Forget ${memory.text}`}
              disabled={busy}
              onClick={() => void run(async () => { await forgetMemory(memory.id); onForgotten(memory.id); }, "Not forgotten.")}
            >
              Forget
            </button>
          </span>
        </>
      )}
      {error && <p className="field-error" role="alert">{error}</p>}
    </li>
  );
}

/** Settings → Memory: what Tesseract has learned, editable, and a way to wipe it. Changes apply immediately. */
export function MemorySection() {
  const [memories, setMemories] = useState<Memory[] | null>(null);
  const [query, setQuery] = useState("");
  const [loadError, setLoadError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [clearError, setClearError] = useState("");

  const load = useCallback(async (search: string) => {
    setLoadError("");
    try {
      setMemories(await listMemories(search));
    } catch (error) {
      setLoadError(errorMessage(error));
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(query), query ? 200 : 0);
    return () => window.clearTimeout(timer);
  }, [load, query]);

  const clear = async () => {
    setClearError("");
    try {
      await forgetEverything();
      setMemories([]);
      setConfirming(false);
    } catch (error) {
      setClearError(`Nothing was forgotten. ${errorMessage(error)}`);
    }
  };

  let body;
  if (loadError) {
    body = (
      <div className="inline-error" role="alert">
        <p>Memories could not be loaded. {loadError}</p>
        <button type="button" className="text-button" onClick={() => void load(query)}>Try again</button>
      </div>
    );
  } else if (!memories) {
    body = <span className="skeleton skeleton-line skeleton-short" aria-label="Loading memories" />;
  } else if (memories.length === 0) {
    body = (
      <p className="field-hint">
        {query ? "No memories match." : "Nothing yet. When you tell Tesseract something worth keeping, it remembers it and shows it here."}
      </p>
    );
  } else {
    body = (
      <ul className="trusted-list" aria-label="Memories">
        {memories.map((memory) => (
          <MemoryRow
            key={memory.id}
            memory={memory}
            onChanged={(changed) => setMemories((all) => all?.map((item) => (item.id === changed.id ? changed : item)) ?? null)}
            onForgotten={(id) => setMemories((all) => all?.filter((item) => item.id !== id) ?? null)}
          />
        ))}
      </ul>
    );
  }

  return (
    <SettingsSection
      id="memory"
      title="Memory"
      description="Things Tesseract has learned about you from your chats. They stay on this computer, and the most recent ones go to your model with each chat."
    >
      <div className="field">
        <label className="field-label" htmlFor="memory-search">Search memories</label>
        <input id="memory-search" type="search" value={query} onChange={(event) => setQuery(event.target.value)} />
      </div>
      {body}
      {memories && memories.length > 0 && !query && (
        confirming ? (
          <div className="chat-confirm" role="group" aria-label="Forget everything?">
            <span>Forget everything Tesseract remembers? This can't be undone.</span>
            <button type="button" className="danger-button" onClick={() => void clear()}>Forget all memories</button>
            <button type="button" className="quiet-button" onClick={() => setConfirming(false)}>Cancel</button>
          </div>
        ) : (
          <button type="button" className="danger-button" onClick={() => setConfirming(true)}>Forget everything</button>
        )
      )}
      {clearError && <p className="field-error" role="alert">{clearError}</p>}
    </SettingsSection>
  );
}
