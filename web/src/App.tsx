import { useCallback, useEffect, useMemo, useState } from "react";
import type { ChatClient } from "./api/types";
import { ChatView } from "./components/ChatView";
import { PasscodeScreen } from "./components/PasscodeScreen";
import { Sidebar } from "./components/Sidebar";
import { useChat } from "./state/useChat";

const KEY_STORAGE = "chatgpi.geminiKey";
const FALLBACK_GREETING =
  "Ask me about NSW Government policies, such as cyber security, risk management, legislative compliance, " +
  "climate change or transport infrastructure planning, and I'll answer with page-level citations.";

type AuthState = "checking" | "signedOut" | "signedIn";

export function App({ client }: { client: ChatClient }) {
  const [auth, setAuth] = useState<AuthState>("checking");
  const [notice, setNotice] = useState<string | undefined>();

  useEffect(() => {
    let cancelled = false;
    client.checkSession().then((ok) => !cancelled && setAuth(ok ? "signedIn" : "signedOut"));
    return () => {
      cancelled = true;
    };
  }, [client]);

  if (auth === "checking") {
    return (
      <div className="gate" role="status" aria-label="Loading">
        <span className="dots" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
      </div>
    );
  }

  if (auth === "signedOut") {
    return (
      <PasscodeScreen
        client={client}
        notice={notice}
        onAuthenticated={() => {
          setNotice(undefined);
          setAuth("signedIn");
        }}
      />
    );
  }

  return (
    <Workspace
      client={client}
      onSignedOut={(message) => {
        setNotice(message);
        setAuth("signedOut");
      }}
    />
  );
}

const isNarrow = () => typeof window.matchMedia === "function" && window.matchMedia("(max-width: 860px)").matches;

function Workspace({ client, onSignedOut }: { client: ChatClient; onSignedOut: (notice?: string) => void }) {
  const [apiKey, setApiKey] = useState(() => sessionStorage.getItem(KEY_STORAGE) ?? "");
  // The sidebar starts collapsed; the visitor opens it from the header.
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [greeting, setGreeting] = useState(FALLBACK_GREETING);

  useEffect(() => {
    client.greeting().then((g) => g && setGreeting(g)).catch(() => undefined);
  }, [client]);

  useEffect(() => {
    if (!sidebarOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setSidebarOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sidebarOpen]);

  const onAuthRequired = useCallback(() => onSignedOut("Your session has expired. Please enter the passcode again."), [onSignedOut]);
  const chatOptions = useMemo(() => ({ apiKey, onAuthRequired }), [apiKey, onAuthRequired]);
  const chat = useChat(client, chatOptions);

  const updateKey = (key: string) => {
    setApiKey(key);
    if (key) sessionStorage.setItem(KEY_STORAGE, key);
    else sessionStorage.removeItem(KEY_STORAGE);
  };

  // On phones the sidebar covers the chat, so close it after a choice; on wide screens leave it open.
  const thenCloseOnNarrow = (fn: () => void) => () => {
    fn();
    if (isNarrow()) setSidebarOpen(false);
  };

  return (
    <div className={`layout ${sidebarOpen ? "sidebar-open" : ""}`}>
      <Sidebar
        open={sidebarOpen}
        conversations={chat.conversations}
        currentId={chat.current.id}
        apiKey={apiKey}
        onApiKeyChange={updateKey}
        onNew={thenCloseOnNarrow(chat.newConversation)}
        onSwitch={(id) => thenCloseOnNarrow(() => chat.switchConversation(id))()}
        onClear={thenCloseOnNarrow(chat.clearConversation)}
        onSignOut={async () => {
          await client.logout();
          updateKey("");
          onSignedOut();
        }}
        onClose={() => setSidebarOpen(false)}
      />
      <ChatView
        conversation={chat.current}
        greeting={greeting}
        busy={chat.busy}
        sidebarOpen={sidebarOpen}
        onSend={chat.send}
        onStop={chat.stop}
        onToggleSidebar={() => setSidebarOpen((o) => !o)}
        onNewChat={chat.newConversation}
      />
    </div>
  );
}
