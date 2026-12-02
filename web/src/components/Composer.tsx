import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowUpIcon, StopIcon } from "./Icons";

export const MAX_PROMPT_CHARS = 1000;

interface Props {
  busy: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
}

export function Composer({ busy, onSend, onStop }: Props) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const fit = () => {
      const el = ref.current;
      if (!el) return;
      el.style.height = "auto";
      el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
    };
    fit();
    // The height depends on the width too (rotation, resizing, the sidebar opening).
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [text]);

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (busy || !text.trim()) return;
    onSend(text);
    setText("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  const remaining = MAX_PROMPT_CHARS - text.length;
  return (
    <form className="composer glass" onSubmit={submit}>
      <label htmlFor="prompt" className="visually-hidden">
        Ask about NSW Government policies
      </label>
      <textarea
        id="prompt"
        ref={ref}
        rows={1}
        placeholder="Ask a policy question…"
        value={text}
        maxLength={MAX_PROMPT_CHARS}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
      />
      {remaining <= 100 && (
        <span className="counter" aria-live="polite">
          {remaining} left
        </span>
      )}
      {busy ? (
        <button type="button" className="send stop" onClick={onStop} aria-label="Stop answering">
          <StopIcon />
        </button>
      ) : (
        <button type="submit" className="send" disabled={!text.trim()} aria-label="Send question">
          <ArrowUpIcon />
        </button>
      )}
    </form>
  );
}
