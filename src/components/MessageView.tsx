import { memo, MouseEvent, useState } from "react";
import Markdown, { Components } from "react-markdown";
import { Message, ToolActivity } from "../hooks/useChat";
import { toolLabel } from "../lib/capabilities";
import { SidecarError, errorMessage, openExternal } from "../lib/sidecar";
import { forgetMemory } from "../services/memory";
import type { ApprovalDecision } from "../services/api";
import { ApprovalCard } from "./ApprovalCard";

// Links in answers open in the system browser; navigating the app webview would lose the session.
const markdownComponents: Components = {
  a: ({ href, children }) => (
    <a
      href={href}
      onClick={(event: MouseEvent<HTMLAnchorElement>) => {
        event.preventDefault();
        if (href) void openExternal(href);
      }}
    >
      {children}
    </a>
  ),
};

const STATUS_TEXT: Record<ToolActivity["status"], string> = {
  running: "Working",
  done: "Done",
  error: "Failed",
  declined: "Not allowed",
};

function RememberedRow({ memory }: Readonly<{ memory: { id: string; text: string } }>) {
  const [state, setState] = useState<"kept" | "undoing" | "forgotten">("kept");
  const [error, setError] = useState("");
  const undo = async () => {
    setState("undoing");
    setError("");
    try {
      await forgetMemory(memory.id);
      setState("forgotten");
    } catch (caught) {
      if (caught instanceof SidecarError && caught.status === 404) {
        setState("forgotten"); // already forgotten, e.g. from Settings
        return;
      }
      setState("kept");
      setError(`Not undone. ${errorMessage(caught)}`);
    }
  };
  return (
    <li className="tool-row tool-remembered">
      <span className="tool-label">{state === "forgotten" ? <s>Remembered: {memory.text}</s> : `Remembered: ${memory.text}`}</span>
      {state === "forgotten" ? (
        <span className="tool-status">Forgotten</span>
      ) : (
        <button type="button" className="text-button" aria-label={`Undo remembering ${memory.text}`} disabled={state === "undoing"} onClick={() => void undo()}>
          Undo
        </button>
      )}
      {error && <p className="tool-error" role="alert">{error}</p>}
    </li>
  );
}

function ToolRow({ tool }: Readonly<{ tool: ToolActivity }>) {
  if (tool.remembered) return <RememberedRow memory={tool.remembered} />;
  return (
    <li className={`tool-row tool-${tool.status}`} title={tool.name}>
      <span className="tool-label">{toolLabel(tool.name)}</span>
      <span className="tool-status">{STATUS_TEXT[tool.status]}</span>
      {tool.error && <p className="tool-error">{tool.error}</p>}
      {tool.preview && <img className="tool-preview" src={tool.preview} alt={`Screenshot from: ${toolLabel(tool.name)}`} />}
    </li>
  );
}

interface MessageViewProps {
  message: Message;
  isStreaming: boolean;
  onOpenSettings: () => void;
  onAnswer: (approvalId: string, decision: ApprovalDecision) => void;
}

function MessageViewInner({ message, isStreaming, onOpenSettings, onAnswer }: Readonly<MessageViewProps>) {
  if (message.role === "user") {
    return (
      <article className="message message-user" aria-label="You said">
        <p>{message.content}</p>
      </article>
    );
  }

  const waiting = isStreaming && !message.content && message.tools.length === 0 && message.approvals.length === 0 && !message.error;
  return (
    <article className="message message-assistant" aria-label="Tesseract replied" aria-busy={isStreaming}>
      {message.tools.length > 0 && (
        <ul className="tool-log" aria-label="What Tesseract did">
          {message.tools.map((tool) => <ToolRow key={tool.id} tool={tool} />)}
        </ul>
      )}
      {message.approvals.map((approval) => <ApprovalCard key={approval.id} approval={approval} onAnswer={onAnswer} />)}
      {waiting && <p className="thinking">Thinking</p>}
      {message.content && (
        <div className="markdown">
          <Markdown components={markdownComponents}>{message.content}</Markdown>
        </div>
      )}
      {message.stopped && <p className="message-note">Stopped before finishing.</p>}
      {message.error && (
        <div className="inline-error" role="alert">
          <p>{message.error.message}</p>
          {message.error.code === "no_api_key" && (
            <button type="button" className="text-button" onClick={onOpenSettings}>
              Connect an account
            </button>
          )}
        </div>
      )}
    </article>
  );
}

export const MessageView = memo(MessageViewInner);
