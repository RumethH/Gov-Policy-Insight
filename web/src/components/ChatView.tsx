import { useEffect, useRef } from "react";
import { SUGGESTED_QUESTIONS } from "../state/documents";
import type { Conversation } from "../state/useChat";
import { Composer } from "./Composer";
import { MessageView } from "./MessageView";

interface Props {
  conversation: Conversation;
  greeting: string;
  busy: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  onOpenMenu: () => void;
}

export function ChatView({ conversation, greeting, busy, onSend, onStop, onOpenMenu }: Props) {
  const endRef = useRef<HTMLDivElement>(null);
  const last = conversation.messages[conversation.messages.length - 1];

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [conversation.messages.length, last?.content.length]);

  const empty = conversation.messages.length === 0;
  return (
    <main className="chat">
      <header className="chat-header">
        <button type="button" className="menu" onClick={onOpenMenu} aria-label="Open menu">
          ☰
        </button>
        <h1>{empty ? "Policy assistant" : conversation.title}</h1>
      </header>

      <section className="thread" aria-live="polite">
        {empty ? (
          <div className="welcome">
            <h2>What would you like to know?</h2>
            <p>{greeting}</p>
            <ul className="suggestions" aria-label="Example questions">
              {SUGGESTED_QUESTIONS.map((q) => (
                <li key={q}>
                  <button type="button" onClick={() => onSend(q)} disabled={busy}>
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
