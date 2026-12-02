import { useState } from "react";
import type { Conversation } from "../state/useChat";
import { Logo } from "./Logo";

interface Props {
  open: boolean;
  conversations: Conversation[];
  currentId: string;
  apiKey: string;
  onApiKeyChange: (key: string) => void;
  onNew: () => void;
  onSwitch: (id: string) => void;
  onClear: () => void;
  onSignOut: () => void;
  onClose: () => void;
}

export function Sidebar(props: Props) {
  const { open, conversations, currentId, apiKey, onApiKeyChange, onNew, onSwitch, onClear, onSignOut, onClose } = props;
  const [draftKey, setDraftKey] = useState(apiKey);
  const history = conversations.filter((c) => c.messages.length > 0);

  return (
    <>
      <div className={`scrim ${open ? "visible" : ""}`} onClick={onClose} aria-hidden="true" />
      <aside className={`sidebar ${open ? "open" : ""}`} aria-label="Conversations and settings">
        <div className="brand">
          <Logo />
          <div>
            <strong>chatGPI</strong>
            <span>NSW Policy Intelligence</span>
          </div>
        </div>

        <button type="button" className="primary block" onClick={onNew}>
          + New chat
        </button>

        <nav className="history" aria-label="Recent conversations">
          <h2>Recent</h2>
          {history.length === 0 ? (
            <p className="muted">No conversations yet.</p>
          ) : (
            <ul>
              {history.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    className={c.id === currentId ? "history-item active" : "history-item"}
                    aria-current={c.id === currentId ? "true" : undefined}
                    onClick={() => onSwitch(c.id)}
                    title={c.title}
                  >
                    {c.title}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </nav>

        <details className="settings">
          <summary>Settings</summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              onApiKeyChange(draftKey.trim());
            }}
          >
            <label htmlFor="gemini-key">Your Gemini API key (optional)</label>
            <p className="muted small">
              Only needed if the demo’s free AI allowance runs out. It’s kept in this browser tab and sent only to this
              site’s API.
            </p>
            <input
              id="gemini-key"
              type="password"
              autoComplete="off"
              spellCheck={false}
              placeholder="AIza…"
              value={draftKey}
              onChange={(e) => setDraftKey(e.target.value)}
              maxLength={100}
            />
            <div className="row">
              <button type="submit" className="secondary" disabled={draftKey.trim() === apiKey}>
                Save key
              </button>
              {apiKey && (
                <button
                  type="button"
                  className="ghost"
                  onClick={() => {
                    setDraftKey("");
                    onApiKeyChange("");
                  }}
                >
                  Clear key
                </button>
              )}
            </div>
            {apiKey && <p className="ok small">Using your key for this tab.</p>}
          </form>
          <button type="button" className="ghost block" onClick={onClear}>
            Clear this conversation
          </button>
        </details>

        <button type="button" className="ghost block signout" onClick={onSignOut}>
          Sign out
        </button>
      </aside>
    </>
  );
}
