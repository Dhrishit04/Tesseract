import { FormEvent, useEffect, useRef, useState } from "react";
import { errorMessage } from "../lib/sidecar";
import { listModels } from "../services/api";
import { getAccounts } from "../services/accounts";
import { Settings, getSettings, saveSettings } from "../services/settings";
import { GoogleAccountSection } from "./GoogleAccountSection";
import { TextField } from "./fields";
import { AccountsSection } from "./settings/AccountsSection";

type Step = "name" | "model" | "google";

/** True when Tesseract knows who you are and can reach a model, so it can greet you. */
export async function readyToGreet(): Promise<boolean> {
  const [settings, accounts] = await Promise.all([getSettings(), getAccounts()]);
  const connected = accounts.chatgpt.connected || accounts.anthropic.connected || accounts.openrouter.connected;
  return Boolean(settings.profile.name.trim()) && connected;
}

/** If the saved default model belongs to an account that isn't connected, use the first model that is. */
async function settleDefaultModel(settings: Settings): Promise<Settings> {
  try {
    const { models } = await listModels();
    if (models.length && !models.some((model) => model.id === settings.default_model)) {
      return { ...settings, default_model: models[0].id };
    }
  } catch {
    // keep the saved choice; the greeting will say what's missing
  }
  return settings;
}

interface OnboardingProps {
  /** Called when the sheet closes; `finished` is true when the owner went through it rather than skipping. */
  onClose: (finished: boolean) => void;
}

/** First run: what to call you, a model to talk with, and optionally Google. Then Tesseract greets you. */
export function Onboarding({ onClose }: Readonly<OnboardingProps>) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [step, setStep] = useState<Step>("name");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [hasModel, setHasModel] = useState(false);

  useEffect(() => {
    dialogRef.current?.showModal();
    getSettings().then(setSettings, (caught) => setError(errorMessage(caught)));
  }, []);

  const checkModel = () => {
    getAccounts()
      .then((accounts) => setHasModel(accounts.chatgpt.connected || accounts.anthropic.connected || accounts.openrouter.connected))
      .catch(() => setHasModel(false));
  };

  useEffect(checkModel, []);

  const persist = async (next: Settings) => {
    setBusy(true);
    setError("");
    try {
      await saveSettings(next);
      setSettings(next);
      return true;
    } catch (caught) {
      setError(`Not saved. ${errorMessage(caught)}`);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const saveName = async (event: FormEvent) => {
    event.preventDefault();
    if (!settings || !settings.profile.name.trim()) {
      setError("Tell Tesseract your name, or choose Not now.");
      return;
    }
    if (await persist(settings)) setStep("model");
  };

  const finish = async () => {
    if (!settings) return;
    if (await persist(await settleDefaultModel(settings))) close(true);
  };

  const close = (finished: boolean) => {
    dialogRef.current?.close();
    onClose(finished);
  };

  const setProfile = (patch: Partial<Settings["profile"]>) =>
    setSettings((current) => current && { ...current, profile: { ...current.profile, ...patch } });

  return (
    <dialog
      ref={dialogRef}
      className="onboarding"
      aria-labelledby="onboarding-title"
      onCancel={(event) => {
        event.preventDefault();
        close(false);
      }}
    >
      <p className="onboarding-step">Step {step === "name" ? 1 : step === "model" ? 2 : 3} of 3</p>
      {step === "name" && (
        <form onSubmit={(event) => void saveName(event)}>
          <h2 id="onboarding-title">Hi. What should I call you?</h2>
          {settings ? (
            <>
              <TextField label="Your name" value={settings.profile.name} autoComplete="given-name" onChange={(name) => setProfile({ name })} />
              <TextField
                label="What should Tesseract call you?"
                value={settings.profile.address_as}
                placeholder="boss"
                hint="Optional. Any name or nickname."
                onChange={(address_as) => setProfile({ address_as })}
              />
            </>
          ) : (
            !error && <span className="skeleton skeleton-line" aria-label="Loading" />
          )}
          {error && <p className="field-error" role="alert">{error}</p>}
          <div className="onboarding-actions">
            <button type="button" className="quiet-button" onClick={() => close(false)}>Not now</button>
            <button type="submit" className="primary-button" disabled={!settings || busy}>Continue</button>
          </div>
        </form>
      )}
      {step === "model" && (
        <div>
          <h2 id="onboarding-title">Connect a model</h2>
          <p className="field-hint">Tesseract thinks with a model from one of these accounts. Signing in with ChatGPT is the quickest.</p>
          <AccountsSection onChange={checkModel} />
          <div className="onboarding-actions">
            <button type="button" className="quiet-button" onClick={() => close(false)}>Not now</button>
            <button type="button" className="primary-button" disabled={!hasModel} onClick={() => setStep("google")}>Continue</button>
          </div>
        </div>
      )}
      {step === "google" && settings && (
        <div>
          <h2 id="onboarding-title" className="visually-hidden">Connect Google</h2>
          <GoogleAccountSection google={settings.google} onChange={(google) => setSettings({ ...settings, google })} />
          {error && <p className="field-error" role="alert">{error}</p>}
          <div className="onboarding-actions">
            <button type="button" className="primary-button" disabled={busy} onClick={() => void finish()}>Done</button>
          </div>
        </div>
      )}
    </dialog>
  );
}
