import { FormEvent, useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../lib/sidecar";
import {
  InstalledPlugin,
  Marketplace,
  MarketplacePlugin,
  PluginDetails,
  addMarketplace,
  installPlugin,
  listInstalled,
  listMarketplaces,
  refreshMarketplace,
  removeMarketplace,
  setPluginEnabled,
  uninstallPlugin,
  updatePlugin,
} from "../../services/extensions";

/** Run an action with a busy flag and an error line, then reload. */
function useAction(onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await action();
      onDone();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

function PluginContents({ plugin }: Readonly<{ plugin: PluginDetails }>) {
  return (
    <>
      {plugin.skills.length > 0 && (
        <p className="field-hint">Skills: {plugin.skills.map((skill) => skill.name).join(", ")}</p>
      )}
      {(plugin.commands?.length ?? 0) > 0 && (
        <p className="field-hint">Commands: {plugin.commands?.map((command) => `/${plugin.name}:${command.name}`).join(", ")}</p>
      )}
      {plugin.mcp_servers.length > 0 && (
        <p className="field-hint">MCP servers: {plugin.mcp_servers.map((server) => server.name).join(", ")}</p>
      )}
      {plugin.unsupported.length > 0 && (
        <p className="field-hint">Not supported in Tesseract: {plugin.unsupported.join(", ")}</p>
      )}
    </>
  );
}

/** The exact programs a plugin would start, and a way to allow them. */
function ProgramsConfirm({ name, details, intro, action, busy, onCancel, onConfirm }: Readonly<{
  name: string;
  details: PluginDetails;
  intro: string;
  action: string;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}>) {
  const programs = details.mcp_servers.filter((server) => server.type === "stdio");
  return (
    <div className="install-confirm" role="group" aria-label={`Confirm ${name}`}>
      <p>{intro} {programs.length === 1 ? "this program" : "these programs"} on your computer whenever {name} is on:</p>
      <ul>
        {programs.map((server) => <li key={server.name}><code>{server.command}</code></li>)}
      </ul>
      <PluginContents plugin={details} />
      <div className="form-actions">
        <button type="button" className="quiet-button" onClick={onCancel}>Cancel</button>
        <button type="button" className="primary-button" disabled={busy} onClick={onConfirm}>{action}</button>
      </div>
    </div>
  );
}

function InstalledRow({ plugin, onChanged }: Readonly<{ plugin: InstalledPlugin; onChanged: () => void }>) {
  const { busy, error, run } = useAction(onChanged);
  const [confirming, setConfirming] = useState(false);
  const [pendingUpdate, setPendingUpdate] = useState<PluginDetails | null>(null);
  const update = (confirmed: boolean) =>
    run(async () => {
      const result = await updatePlugin(plugin.id, confirmed);
      setPendingUpdate(result.needs_confirmation ? result.plugin : null);
    });
  // Shown at once; the reload after saving settles it (and a failure puts it back).
  const [enabled, setEnabled] = useState(plugin.enabled);
  useEffect(() => setEnabled(plugin.enabled), [plugin.enabled]);
  const toggle = (next: boolean) => {
    setEnabled(next);
    void run(() => setPluginEnabled(plugin.id, next).catch((caught) => {
      setEnabled(!next);
      throw caught;
    }));
  };
  return (
    <li className="extension-card" aria-label={plugin.id}>
      <div className="extension-head">
        <div>
          <h3>{plugin.name}</h3>
          <p className="field-hint">{plugin.marketplace}{plugin.version ? ` · ${plugin.version}` : ""}</p>
        </div>
        <label className="inline-toggle">
          <input type="checkbox" checked={enabled} disabled={busy} aria-label={`Use ${plugin.name}`} onChange={(event) => toggle(event.target.checked)} />
          <span>On</span>
        </label>
      </div>
      {plugin.description && <p>{plugin.description}</p>}
      {plugin.error ? <p className="field-error">{plugin.error}</p> : <PluginContents plugin={plugin} />}
      <div className="extension-actions">
        <button type="button" className="secondary-button" disabled={busy || Boolean(pendingUpdate)} onClick={() => void update(false)}>Update</button>
        {!confirming && <button type="button" className="quiet-button" onClick={() => setConfirming(true)}>Remove</button>}
      </div>
      {pendingUpdate && (
        <ProgramsConfirm
          name={plugin.name}
          details={pendingUpdate}
          intro="The new version starts"
          action="Update and allow"
          busy={busy}
          onCancel={() => setPendingUpdate(null)}
          onConfirm={() => void update(true)}
        />
      )}
      {confirming && (
        <div className="chat-confirm" role="group" aria-label={`Remove ${plugin.name}?`}>
          <span>Remove {plugin.name}?</span>
          <button type="button" className="danger-button" disabled={busy} onClick={() => void run(() => uninstallPlugin(plugin.id))}>Remove plugin</button>
          <button type="button" className="quiet-button" onClick={() => setConfirming(false)}>Cancel</button>
        </div>
      )}
      {busy && <p className="field-hint" role="status">Working</p>}
      {error && <p className="field-error" role="alert">{error}</p>}
    </li>
  );
}

export function InstalledTab() {
  const [plugins, setPlugins] = useState<InstalledPlugin[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const load = useCallback(async () => {
    try {
      setPlugins(await listInstalled());
      setLoadError("");
    } catch (error) {
      setLoadError(errorMessage(error));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  if (loadError) {
    return (
      <div className="inline-error" role="alert">
        <p>Plugins could not be loaded. {loadError}</p>
        <button type="button" className="text-button" onClick={() => void load()}>Try again</button>
      </div>
    );
  }
  if (!plugins) return <span className="skeleton skeleton-line" aria-label="Loading plugins" />;
  if (plugins.length === 0) {
    return (
      <p className="field-hint">
        No plugins installed. Add a marketplace under <a href="#/extensions/plugins/marketplaces">Marketplaces</a>, then install from it.
      </p>
    );
  }
  return (
    <ul className="extension-list" aria-label="Installed plugins">
      {plugins.map((plugin) => <InstalledRow key={plugin.id} plugin={plugin} onChanged={() => void load()} />)}
    </ul>
  );
}

function MarketplacePluginRow({ plugin, onChanged }: Readonly<{ plugin: MarketplacePlugin; onChanged: () => void }>) {
  const { busy, error, run } = useAction(onChanged);
  const [pending, setPending] = useState<PluginDetails | null>(null);

  const install = (confirmed: boolean) =>
    run(async () => {
      const result = await installPlugin(plugin.id, confirmed);
      setPending(result.needs_confirmation ? result.plugin : null);
    });

  return (
    <li className="marketplace-plugin" aria-label={plugin.name}>
      <div className="extension-head">
        <div>
          <strong>{plugin.name}</strong>
          {plugin.version && <span className="field-hint"> · {plugin.version}</span>}
          {plugin.description && <p className="field-hint">{plugin.description}</p>}
        </div>
        {plugin.installed ? (
          <span className="status-badge status-connected">Installed</span>
        ) : (
          !pending && <button type="button" className="secondary-button" disabled={busy} aria-label={`Install ${plugin.name}`} onClick={() => void install(false)}>Install</button>
        )}
      </div>
      {pending && (
        <ProgramsConfirm
          name={plugin.name}
          details={pending}
          intro="It starts"
          action="Install and allow"
          busy={busy}
          onCancel={() => setPending(null)}
          onConfirm={() => void install(true)}
        />
      )}
      {busy && <p className="field-hint" role="status">Working</p>}
      {error && <p className="field-error" role="alert">{error}</p>}
    </li>
  );
}

function MarketplaceCard({ marketplace, onChanged }: Readonly<{ marketplace: Marketplace; onChanged: () => void }>) {
  const { busy, error, run } = useAction(onChanged);
  const [confirming, setConfirming] = useState(false);
  const source = marketplace.source;
  const where = source.repo ?? source.url ?? source.path ?? "";
  return (
    <li className="extension-card" aria-label={marketplace.name}>
      <div className="extension-head">
        <div>
          <h3>{marketplace.name}</h3>
          <p className="field-hint">{where}</p>
        </div>
        <div className="extension-actions">
          <button type="button" className="secondary-button" disabled={busy} onClick={() => void run(() => refreshMarketplace(marketplace.name))}>Refresh</button>
          {!confirming && <button type="button" className="quiet-button" onClick={() => setConfirming(true)}>Remove</button>}
        </div>
      </div>
      {confirming && (
        <div className="chat-confirm" role="group" aria-label={`Remove ${marketplace.name}?`}>
          <span>Remove {marketplace.name} and the plugins installed from it?</span>
          <button type="button" className="danger-button" disabled={busy} onClick={() => void run(() => removeMarketplace(marketplace.name))}>Remove marketplace</button>
          <button type="button" className="quiet-button" onClick={() => setConfirming(false)}>Cancel</button>
        </div>
      )}
      {marketplace.error && <p className="field-error">{marketplace.error}</p>}
      {marketplace.plugins.length > 0 && (
        <ul className="marketplace-plugins" aria-label={`Plugins in ${marketplace.name}`}>
          {marketplace.plugins.map((plugin) => <MarketplacePluginRow key={plugin.id} plugin={plugin} onChanged={onChanged} />)}
        </ul>
      )}
      {busy && <p className="field-hint" role="status">Working</p>}
      {error && <p className="field-error" role="alert">{error}</p>}
    </li>
  );
}

export function MarketplacesTab() {
  const [marketplaces, setMarketplaces] = useState<Marketplace[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [source, setSource] = useState("");
  const load = useCallback(async () => {
    try {
      setMarketplaces(await listMarketplaces());
      setLoadError("");
    } catch (error) {
      setLoadError(errorMessage(error));
    }
  }, []);
  const { busy, error, run } = useAction(() => void load());

  useEffect(() => {
    void load();
  }, [load]);

  const add = (event: FormEvent) => {
    event.preventDefault();
    if (!source.trim()) return;
    void run(async () => {
      await addMarketplace(source.trim());
      setSource("");
    });
  };

  let list;
  if (loadError) {
    list = (
      <div className="inline-error" role="alert">
        <p>Marketplaces could not be loaded. {loadError}</p>
        <button type="button" className="text-button" onClick={() => void load()}>Try again</button>
      </div>
    );
  } else if (!marketplaces) {
    list = <span className="skeleton skeleton-line" aria-label="Loading marketplaces" />;
  } else if (marketplaces.length === 0) {
    list = <p className="field-hint">No marketplaces yet. Claude Code plugin marketplaces work here: their skills and MCP servers.</p>;
  } else {
    list = (
      <ul className="extension-list" aria-label="Marketplaces">
        {marketplaces.map((marketplace) => <MarketplaceCard key={marketplace.name} marketplace={marketplace} onChanged={() => void load()} />)}
      </ul>
    );
  }

  return (
    <div className="extension-tab">
      <form className="extension-toolbar" onSubmit={add}>
        <label className="visually-hidden" htmlFor="marketplace-source">Marketplace source</label>
        <input
          id="marketplace-source"
          value={source}
          placeholder="owner/repo, a git URL or a folder path"
          spellCheck={false}
          onChange={(event) => setSource(event.target.value)}
        />
        <button type="submit" className="primary-button" disabled={busy || !source.trim()}>Add marketplace</button>
      </form>
      {busy && <p className="field-hint" role="status">Adding marketplace</p>}
      {error && <p className="field-error" role="alert">{error}</p>}
      {list}
    </div>
  );
}
