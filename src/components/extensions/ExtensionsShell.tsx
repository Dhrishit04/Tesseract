import type { ExtensionsTab } from "../../lib/route";
import { McpServersTab } from "./McpServersTab";
import { InstalledTab, MarketplacesTab } from "./PluginsTab";

/** Extensions: MCP servers, and plugins with Installed / Marketplaces sub-tabs. Changes apply immediately. */
export function ExtensionsShell({ tab }: Readonly<{ tab: ExtensionsTab }>) {
  const plugins = tab !== "mcp";
  return (
    <div className="settings-layout extensions-layout">
      <nav className="settings-nav" aria-label="Extensions sections">
        <ul>
          <li><a href="#/extensions/mcp" aria-current={!plugins ? "page" : undefined}>MCP servers</a></li>
          <li><a href="#/extensions/plugins" aria-current={plugins ? "page" : undefined}>Plugins</a></li>
        </ul>
      </nav>
      <div className="settings-content">
        <h1 className="page-title">Extensions</h1>
        {plugins ? (
          <section aria-labelledby="plugins-title">
            <h2 id="plugins-title" className="visually-hidden">Plugins</h2>
            <nav className="subtabs" aria-label="Plugin views">
              <a href="#/extensions/plugins/installed" aria-current={tab === "installed" ? "page" : undefined}>Installed</a>
              <a href="#/extensions/plugins/marketplaces" aria-current={tab === "marketplaces" ? "page" : undefined}>Marketplaces</a>
            </nav>
            {tab === "installed" ? <InstalledTab /> : <MarketplacesTab />}
          </section>
        ) : (
          <section aria-labelledby="mcp-title">
            <h2 id="mcp-title" className="extensions-heading">MCP servers</h2>
            <p className="field-hint">Tools from MCP servers. Those marked read only run freely; the rest ask you first, like everything else.</p>
            <McpServersTab />
          </section>
        )}
      </div>
    </div>
  );
}
