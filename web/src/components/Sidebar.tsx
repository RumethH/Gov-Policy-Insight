import { useState } from "react";
import type { Conversation } from "../state/useChat";
import { NewChatIcon, SettingsIcon, SidebarIcon, SignOutIcon } from "./Icons";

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
      {/* Closed by default. While closed it's inert, so it can't be tabbed into or read out. */}
      <aside id="sidebar" className={`sidebar glass ${open ? "open" : ""}`} aria-label="Conversations and settings" inert={!open}>
        <div className="sidebar-top">
          <span className="wordmark">chatGPI</span>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close sidebar">
            <SidebarIcon />
          </button>
        </div>

        <button type="button" className="nav-button" onClick={onNew}>
          <NewChatIcon size={16} />
          New chat
        </button>

        <nav className="history" aria-label="Recent conversations">
          <h2>Recent</h2>
          {history.length === 0 ? (
            <p className="muted small">Your conversations will appear here.</p>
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
                    <span className="history-title">{c.title}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </nav>

        <div className="sidebar-bottom">
          <details className="settings">
            <summary>
              <SettingsIcon size={16} />
              Settings
            </summary>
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

          <button type="button" className="nav-button subtle" onClick={onSignOut}>
            <SignOutIcon size={16} />
            Sign out
          </button>
        </div>
      </aside>
    </>
  );
}
