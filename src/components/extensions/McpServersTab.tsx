import { FormEvent, useCallback, useEffect, useId, useState } from "react";
import { errorMessage, openExternal } from "../../lib/sidecar";
import {
  McpServer,
  McpServerConfig,
  ServerStatus,
  Transport,
  addServer,
  editServer,
  formatPairs,
  listServers,
  parsePairs,
  reconnectServer,
  removeServer,
  setServerEnabled,
  signInServer,
} from "../../services/extensions";

const POLL_MS = 1500;

const STATUS_TEXT: Record<ServerStatus, string> = {
  connecting: "Connecting",
  connected: "Connected",
  failed: "Failed",
  needs_auth: "Needs sign-in",
  disabled: "Off",
};

const TRANSPORTS: { value: Transport; label: string; hint: string }[] = [
  { value: "stdio", label: "Local program", hint: "Tesseract starts a command on this computer (stdio)" },
  { value: "http", label: "Remote (HTTP)", hint: "A server URL using streamable HTTP" },
  { value: "sse", label: "Remote (SSE)", hint: "An older server URL using server-sent events" },
];

interface Draft {
  name: string;
  type: Transport;
  command: string;
  args: string;
  env: string;
  url: string;
  headers: string;
}

const EMPTY_DRAFT: Draft = { name: "", type: "stdio", command: "", args: "", env: "", url: "", headers: "" };

/** Well-known servers to start from; each opens the form filled in, for you to check and finish. */
const SUGGESTED: { draft: Draft; summary: string; needs: string }[] = [
  {
    draft: { ...EMPTY_DRAFT, name: "notion", type: "http", url: "https://mcp.notion.com/mcp" },
    summary: "Search, read and edit your Notion pages.",
    needs: "Sign in with Notion after adding.",
  },
  {
    draft: { ...EMPTY_DRAFT, name: "github", type: "http", url: "https://api.githubcopilot.com/mcp/", headers: "Authorization: Bearer YOUR_GITHUB_TOKEN" },
    summary: "Issues, pull requests and code on GitHub.",
    needs: "A GitHub personal access token in place of YOUR_GITHUB_TOKEN.",
  },
  {
    draft: { ...EMPTY_DRAFT, name: "fetch", command: "uvx", args: "mcp-server-fetch" },
    summary: "Read any web page as text, without automating a browser.",
    needs: "uv installed (docs.astral.sh/uv).",
  },
  {
    draft: { ...EMPTY_DRAFT, name: "time", command: "uvx", args: "mcp-server-time" },
    summary: "Current time and conversions between time zones.",
    needs: "uv installed (docs.astral.sh/uv).",
  },
  {
    draft: { ...EMPTY_DRAFT, name: "git", command: "uvx", args: "mcp-server-git" },
    summary: "Read history, diffs and branches of git repositories.",
    needs: "uv installed (docs.astral.sh/uv).",
  },
];

function toDraft(server: McpServer): Draft {
  const config = server.config;
  return {
    name: server.name,
    type: server.type,
    command: config.command ?? "",
    args: (config.args ?? []).join("\n"),
    env: formatPairs(config.env, "="),
    url: config.url ?? "",
    headers: formatPairs(config.headers, ": "),
  };
}

function toConfig(draft: Draft): { config?: McpServerConfig; error?: string } {
  if (draft.type === "stdio") {
    const env = parsePairs(draft.env, "=");
    if (env.error) return { error: `Environment: ${env.error}` };
    const args = draft.args.split("\n").map((arg) => arg.trim()).filter(Boolean);
    return { config: { type: "stdio", command: draft.command.trim(), args, env: env.pairs } };
  }
  const headers = parsePairs(draft.headers, ":");
  if (headers.error) return { error: `Headers: ${headers.error}` };
  return { config: { type: draft.type, url: draft.url.trim(), headers: headers.pairs } };
}

function ServerForm({ initial, start, onSaved, onCancel }: Readonly<{
  initial: McpServer | null;
  start?: Draft;
  onSaved: (server: McpServer) => void;
  onCancel: () => void;
}>) {
  const id = useId();
  const [draft, setDraft] = useState<Draft>(initial ? toDraft(initial) : start ?? EMPTY_DRAFT);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const { config, error: problem } = toConfig(draft);
    if (!config) {
      setError(problem ?? "Check the fields.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      onSaved(initial ? await editServer(initial.name, draft.name.trim(), config) : await addServer(draft.name.trim(), config));
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="extension-form" aria-label={initial ? `Edit ${initial.name}` : "Add an MCP server"} onSubmit={(event) => void submit(event)}>
      <div className="field">
        <label className="field-label" htmlFor={`${id}-name`}>Name</label>
        <input id={`${id}-name`} value={draft.name} required maxLength={40} onChange={(event) => set({ name: event.target.value })} />
        <p className="field-hint">Letters, digits, - and _. The model sees its tools as mcp__name__tool.</p>
      </div>
      <fieldset className="transport-cards">
        <legend className="field-label">How Tesseract reaches it</legend>
        {TRANSPORTS.map((transport) => (
          <label key={transport.value} className="transport-card">
            <input type="radio" name={`${id}-type`} value={transport.value} checked={draft.type === transport.value} onChange={() => set({ type: transport.value })} />
            <span className="transport-label">{transport.label}</span>
            <span className="field-hint">{transport.hint}</span>
          </label>
        ))}
      </fieldset>
      {draft.type === "stdio" ? (
        <>
          <div className="field">
            <label className="field-label" htmlFor={`${id}-command`}>Command</label>
            <input id={`${id}-command`} value={draft.command} placeholder="npx" spellCheck={false} onChange={(event) => set({ command: event.target.value })} />
          </div>
          <div className="field">
            <label className="field-label" htmlFor={`${id}-args`}>Arguments</label>
            <textarea id={`${id}-args`} rows={3} value={draft.args} placeholder={"-y\n@modelcontextprotocol/server-everything"} spellCheck={false} onChange={(event) => set({ args: event.target.value })} />
            <p className="field-hint">One per line.</p>
          </div>
          <div className="field">
            <label className="field-label" htmlFor={`${id}-env`}>Environment variables</label>
            <textarea id={`${id}-env`} rows={2} value={draft.env} placeholder="API_KEY=..." spellCheck={false} onChange={(event) => set({ env: event.target.value })} />
            <p className="field-hint">NAME=value, one per line. Saved in ~/.tesseract/extensions.json.</p>
          </div>
        </>
      ) : (
        <>
          <div className="field">
            <label className="field-label" htmlFor={`${id}-url`}>URL</label>
            <input id={`${id}-url`} type="url" value={draft.url} placeholder="https://example.com/mcp" spellCheck={false} onChange={(event) => set({ url: event.target.value })} />
          </div>
          <div className="field">
            <label className="field-label" htmlFor={`${id}-headers`}>Headers</label>
            <textarea id={`${id}-headers`} rows={2} value={draft.headers} placeholder="Authorization: Bearer ..." spellCheck={false} onChange={(event) => set({ headers: event.target.value })} />
            <p className="field-hint">Name: value, one per line. Optional; servers that sign you in don't need them.</p>
          </div>
        </>
      )}
      {error && <p className="field-error" role="alert">{error}</p>}
      <div className="form-actions">
        <button type="button" className="quiet-button" onClick={onCancel}>Cancel</button>
        <button type="submit" className="primary-button" disabled={saving}>{initial ? "Save server" : "Add server"}</button>
      </div>
    </form>
  );
}

function sourceLabel(source: string): string {
  return source.startsWith("plugin:") ? `From plugin ${source.slice(7)}` : "Added by you";
}

function ServerRow({ server, onChanged, onEdit }: Readonly<{ server: McpServer; onChanged: () => void; onEdit: () => void }>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const own = server.source === "user";
  const [enabled, setEnabled] = useState(server.status !== "disabled");
  useEffect(() => setEnabled(server.status !== "disabled"), [server.status]);
  const toggle = (next: boolean) => {
    setEnabled(next);
    void run(() => setServerEnabled(server.name, next).catch((caught) => {
      setEnabled(!next);
      throw caught;
    }));
  };

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await action();
      onChanged();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  };

  const signIn = () =>
    run(async () => {
      const url = await signInServer(server.name);
      if (url) await openExternal(url);
    });

  const reads = server.tools.filter((tool) => tool.read_only).length;
  return (
    <li className="extension-card" aria-label={server.name}>
      <div className="extension-head">
        <div>
          <h3>{server.name}</h3>
          <p className="field-hint">{server.type === "stdio" ? "Local program" : server.config.url} · {sourceLabel(server.source)}</p>
        </div>
        <span className={`status-badge status-${server.status}`}>{STATUS_TEXT[server.status]}</span>
      </div>
      {server.error && server.status !== "connected" && <p className="field-hint extension-error">{server.error}</p>}
      {server.tools.length > 0 && (
        <details className="extension-tools">
          <summary>{server.tools.length} {server.tools.length === 1 ? "tool" : "tools"} ({reads} read only, {server.tools.length - reads} ask first)</summary>
          <ul>
            {server.tools.map((tool) => (
              <li key={tool.name}>
                <code>{tool.name}</code> <span className="field-hint">{tool.read_only ? "reads" : "asks first"}</span>
                {tool.description && <p className="field-hint">{tool.description}</p>}
              </li>
            ))}
          </ul>
        </details>
      )}
      {(server.prompts?.length ?? 0) > 0 && (
        <p className="field-hint">
          Commands: {server.prompts?.map((prompt) => `/mcp__${server.name.replace(/[^A-Za-z0-9_-]/g, "_")}__${prompt.name.replace(/[^A-Za-z0-9_-]/g, "_")}`).join(", ")}
        </p>
      )}
      <div className="extension-actions">
        <label className="inline-toggle">
          <input type="checkbox" checked={enabled} disabled={busy} aria-label={`Use ${server.name}`} onChange={(event) => toggle(event.target.checked)} />
          <span aria-hidden="true">On</span>
        </label>
        {server.status === "needs_auth" && <button type="button" className="primary-button" disabled={busy} onClick={() => void signIn()}>Sign in</button>}
        {server.status === "failed" && <button type="button" className="secondary-button" disabled={busy} onClick={() => void run(() => reconnectServer(server.name))}>Retry now</button>}
        {own && <button type="button" className="quiet-button" onClick={onEdit}>Edit</button>}
        {own && !confirming && <button type="button" className="quiet-button" onClick={() => setConfirming(true)}>Remove</button>}
      </div>
      {confirming && (
        <div className="chat-confirm" role="group" aria-label={`Remove ${server.name}?`}>
          <span>Remove {server.name}? Its sign-in is forgotten too.</span>
          <button type="button" className="danger-button" disabled={busy} onClick={() => void run(() => removeServer(server.name))}>Remove server</button>
          <button type="button" className="quiet-button" onClick={() => setConfirming(false)}>Cancel</button>
        </div>
      )}
      {error && <p className="field-error" role="alert">{error}</p>}
    </li>
  );
}

export function McpServersTab() {
  const [servers, setServers] = useState<McpServer[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [filter, setFilter] = useState("");
  const [editing, setEditing] = useState<McpServer | "new" | null>(null);
  const [start, setStart] = useState<Draft | undefined>(undefined);

  const load = useCallback(async () => {
    try {
      setServers(await listServers());
      setLoadError("");
    } catch (error) {
      setLoadError(errorMessage(error));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Connections change on their own (connecting, reconnecting, a sign-in finishing in the browser).
  const settling = servers?.some((server) => server.status === "connecting" || server.status === "needs_auth" || server.status === "failed");
  useEffect(() => {
    if (!settling) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [settling, load]);

  const shown = (servers ?? []).filter((server) => server.name.toLowerCase().includes(filter.trim().toLowerCase()));

  let list;
  if (loadError) {
    list = (
      <div className="inline-error" role="alert">
        <p>MCP servers could not be loaded. {loadError}</p>
        <button type="button" className="text-button" onClick={() => void load()}>Try again</button>
      </div>
    );
  } else if (!servers) {
    list = <span className="skeleton skeleton-line" aria-label="Loading MCP servers" />;
  } else if (servers.length === 0) {
    list = <p className="field-hint">No MCP servers yet. Add one to give Tesseract more tools; anything that changes something still asks you first.</p>;
  } else {
    list = (
      <ul className="extension-list" aria-label="MCP servers">
        {shown.map((server) => (
          <ServerRow key={server.name} server={server} onChanged={() => void load()} onEdit={() => setEditing(server)} />
        ))}
        {shown.length === 0 && <li className="field-hint">No servers match.</li>}
      </ul>
    );
  }

  return (
    <div className="extension-tab">
      <div className="extension-toolbar">
        <label className="visually-hidden" htmlFor="mcp-filter">Filter servers</label>
        <input id="mcp-filter" type="search" placeholder="Filter servers" value={filter} onChange={(event) => setFilter(event.target.value)} />
        {editing === null && <button type="button" className="primary-button" onClick={() => { setStart(undefined); setEditing("new"); }}>Add server</button>}
      </div>
      {editing !== null && (
        <ServerForm
          key={editing === "new" ? "new" : editing.name}
          initial={editing === "new" ? null : editing}
          start={start}
          onCancel={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            void load();
          }}
        />
      )}
      {list}
      {editing === null && servers && (
        <section className="suggested-servers" aria-labelledby="suggested-title">
          <h2 id="suggested-title" className="field-label">Suggested servers</h2>
          <ul className="extension-list">
            {SUGGESTED.filter((item) => !servers.some((server) => server.name === item.draft.name)).map((item) => (
              <li key={item.draft.name} className="extension-card">
                <div>
                  <h3>{item.draft.name}</h3>
                  <p className="field-hint">{item.summary} {item.needs}</p>
                </div>
                <button type="button" className="secondary-button" aria-label={`Set up ${item.draft.name}`} onClick={() => { setStart(item.draft); setEditing("new"); }}>
                  Set up
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
