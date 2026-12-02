import { useEffect, useRef } from "react";
import { SUGGESTED_QUESTIONS } from "../state/documents";
import type { Conversation } from "../state/useChat";
import { Composer } from "./Composer";
import { NewChatIcon, SidebarIcon } from "./Icons";
import { MessageView } from "./MessageView";

interface Props {
  conversation: Conversation;
  greeting: string;
  busy: boolean;
  sidebarOpen: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  onToggleSidebar: () => void;
  onNewChat: () => void;
}

export function ChatView({ conversation, greeting, busy, sidebarOpen, onSend, onStop, onToggleSidebar, onNewChat }: Props) {
  const endRef = useRef<HTMLDivElement>(null);
  const last = conversation.messages[conversation.messages.length - 1];

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [conversation.messages.length, last?.content.length]);

  const empty = conversation.messages.length === 0;
  return (
    <main className="chat">
      <header className="chat-header">
        {!sidebarOpen && (
          <button
            type="button"
            className="icon-button"
            onClick={onToggleSidebar}
            aria-label="Open sidebar"
            aria-expanded={false}
            aria-controls="sidebar"
          >
            <SidebarIcon />
          </button>
        )}
        {!sidebarOpen && <span className="wordmark">chatGPI</span>}
        <h1 className="chat-title">{empty ? "" : conversation.title}</h1>
        <button type="button" className="icon-button" onClick={onNewChat} aria-label="New chat" disabled={empty}>
          <NewChatIcon />
        </button>
      </header>

      <section className="thread" aria-live="polite">
        {empty ? (
          <div className="welcome">
            <h2>What would you like to know?</h2>
            <p>{greeting}</p>
            <ul className="suggestions" aria-label="Example questions">
              {SUGGESTED_QUESTIONS.map((q) => (
                <li key={q}>
                  <button type="button" className="glass" onClick={() => onSend(q)} disabled={busy}>
                    {q}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          conversation.messages.map((m) => <MessageView key={m.id} message={m} />)
        )}
        <div ref={endRef} />
      </section>

      <footer className="composer-wrap">
        <Composer busy={busy} onSend={onSend} onStop={onStop} />
        <p className="fineprint">Answers come only from the preloaded policies and can be wrong. Check the cited pages.</p>
      </footer>
    </main>
  );
}
