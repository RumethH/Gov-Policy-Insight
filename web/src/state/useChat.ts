import { useCallback, useEffect, useReducer, useRef } from "react";
import type { AnswerMeta, ChatClient, Citation } from "../api/types";
import { AuthRequiredError, RateLimitedError } from "../api/types";

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  meta?: AnswerMeta;
  status?: "pending" | "streaming" | "done" | "error";
}

export interface Conversation {
  id: string;
  title: string;
  messages: Message[];
  updatedAt: number;
}

interface ChatState {
  conversations: Conversation[];
  currentId: string;
}

const STORAGE_KEY = "chatgpi.conversations.v1";
const MAX_CONVERSATIONS = 8;

const newId = () => crypto.randomUUID();

/** A short conversation title cut at a word boundary, never mid-word. */
export function titleFrom(text: string, max = 60): string {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= max) return clean;
  const cut = clean.slice(0, max + 1);
  const lastSpace = cut.lastIndexOf(" ");
  const base = (lastSpace > max * 0.5 ? cut.slice(0, lastSpace) : clean.slice(0, max)).replace(/[\s,.;:!?-]+$/, "");
  return `${base}…`;
}
const blankConversation = (): Conversation => ({ id: newId(), title: "New conversation", messages: [], updatedAt: Date.now() });

type Action =
  | { type: "new" }
  | { type: "switch"; id: string }
  | { type: "clear" }
  | { type: "add"; message: Message; title?: string }
  | { type: "patch"; id: string; patch: Partial<Message> | ((m: Message) => Partial<Message>) };

function updateCurrent(state: ChatState, fn: (c: Conversation) => Conversation): ChatState {
  return {
    ...state,
    conversations: state.conversations.map((c) => (c.id === state.currentId ? fn(c) : c)),
  };
}

function reducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {
    case "new": {
      const current = state.conversations.find((c) => c.id === state.currentId);
      if (current && current.messages.length === 0) return state;
      const fresh = blankConversation();
      return { conversations: [fresh, ...state.conversations].slice(0, MAX_CONVERSATIONS), currentId: fresh.id };
    }
    case "switch":
      return state.conversations.some((c) => c.id === action.id) ? { ...state, currentId: action.id } : state;
    case "clear":
      return updateCurrent(state, (c) => ({ ...c, title: "New conversation", messages: [], updatedAt: Date.now() }));
    case "add":
      return updateCurrent(state, (c) => ({
        ...c,
        title: c.messages.length === 0 && action.title ? action.title : c.title,
        messages: [...c.messages, action.message],
        updatedAt: Date.now(),
      }));
    case "patch":
      return updateCurrent(state, (c) => ({
        ...c,
        messages: c.messages.map((m) =>
          m.id === action.id ? { ...m, ...(typeof action.patch === "function" ? action.patch(m) : action.patch) } : m,
        ),
      }));
  }
}

function loadState(): ChatState {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as ChatState;
      if (Array.isArray(parsed.conversations) && parsed.conversations.length > 0) {
        // Anything that was mid-stream when the page closed can't resume.
        const conversations = parsed.conversations.map((c) => ({
          ...c,
          messages: c.messages.filter((m) => m.status !== "pending" && m.status !== "streaming"),
        }));
        const currentId = conversations.some((c) => c.id === parsed.currentId) ? parsed.currentId : conversations[0].id;
        return { conversations, currentId };
      }
    }
  } catch {
    // Corrupt or unavailable storage: start fresh.
  }
  const fresh = blankConversation();
  return { conversations: [fresh], currentId: fresh.id };
}

export function quotaMessage(meta?: AnswerMeta): boolean {
  return Boolean(meta?.quota_exceeded && !meta.user_key_used);
}

export function useChat(client: ChatClient, options: { apiKey: string; onAuthRequired: () => void }) {
  const [state, dispatch] = useReducer(reducer, undefined, loadState);
  const abortRef = useRef<AbortController | null>(null);
  const busy = state.conversations
    .find((c) => c.id === state.currentId)
    ?.messages.some((m) => m.status === "pending" || m.status === "streaming");

  useEffect(() => {
    // History stays in this browser tab only (sessionStorage), never on the server.
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  }, [state]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const current = state.conversations.find((c) => c.id === state.currentId)!;

  const send = useCallback(
    async (prompt: string) => {
      const text = prompt.trim();
      if (!text || busy) return;
      const assistantId = newId();
      dispatch({ type: "add", message: { id: newId(), role: "user", content: text, status: "done" }, title: titleFrom(text) });
      dispatch({ type: "add", message: { id: assistantId, role: "assistant", content: "", status: "pending" } });

      const controller = new AbortController();
      abortRef.current = controller;
      try {
        await client.ask(text, current.id, {
          apiKey: options.apiKey || undefined,
          signal: controller.signal,
          onCitations: (citations) => dispatch({ type: "patch", id: assistantId, patch: { citations } }),
          onToken: (token) =>
            dispatch({ type: "patch", id: assistantId, patch: (m) => ({ content: m.content + token, status: "streaming" }) }),
          onMeta: (meta) => dispatch({ type: "patch", id: assistantId, patch: { meta } }),
        });
        dispatch({
          type: "patch",
          id: assistantId,
          patch: (m) => ({
            status: "done",
            content: m.content.trim() || "I couldn't generate an answer. Please try rephrasing your question.",
          }),
        });
      } catch (error) {
        if (error instanceof AuthRequiredError) {
          dispatch({ type: "patch", id: assistantId, patch: { status: "error", content: "Your session has expired. Please enter the passcode again." } });
          options.onAuthRequired();
          return;
        }
        if (error instanceof DOMException && error.name === "AbortError") {
          dispatch({ type: "patch", id: assistantId, patch: (m) => ({ status: "done", content: m.content.trim() || "_Stopped._" }) });
          return;
        }
        let content = error instanceof Error ? error.message : "Something went wrong. Please try again.";
        if (error instanceof RateLimitedError && error.retryAfterSeconds) {
          const minutes = Math.ceil(error.retryAfterSeconds / 60);
          content += ` (about ${minutes} minute${minutes === 1 ? "" : "s"})`;
        }
        dispatch({ type: "patch", id: assistantId, patch: { status: "error", content } });
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }
    },
    [busy, client, current.id, options],
  );

  return {
    conversations: state.conversations,
    current,
    busy: Boolean(busy),
    send,
    stop: () => abortRef.current?.abort(),
    newConversation: () => dispatch({ type: "new" }),
    switchConversation: (id: string) => dispatch({ type: "switch", id }),
    clearConversation: () => dispatch({ type: "clear" }),
  };
}
