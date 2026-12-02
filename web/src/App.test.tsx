import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { AuthRequiredError, InvalidPasscodeError, type AskOptions, type ChatClient } from "./api/types";

type AskImpl = (prompt: string, conversationId: string, options: AskOptions) => Promise<void>;

function fakeClient(overrides: { signedIn?: boolean; ask?: AskImpl } = {}) {
  const ask = vi.fn<AskImpl>(
    overrides.ask ??
      (async (_p, _c, o) => {
        o.onCitations?.([{ source: "NSW-Cyber-Security-Policy-2023-2024.pdf", page: 28 }]);
        o.onToken?.("Agencies must report incidents ");
        o.onToken?.("[NSW-Cyber-Security-Policy-2023-2024.pdf, Page 28].");
        o.onMeta?.({ mode: "api" });
      }),
  );
  const client: ChatClient = {
    checkSession: vi.fn(async () => overrides.signedIn ?? true),
    login: vi.fn(async (passcode: string) => {
      if (passcode !== "right") throw new InvalidPasscodeError();
    }),
    logout: vi.fn(async () => undefined),
    greeting: vi.fn(async () => "Hello from the test."),
    ask: ask as unknown as ChatClient["ask"],
  };
  return { client, ask };
}

async function askQuestion(text = "What must agencies report?") {
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText(/ask about nsw government policies/i), `${text}{Enter}`);
  return user;
}

describe("passcode gate", () => {
  it("rejects a wrong passcode and lets the right one in", async () => {
    const { client } = fakeClient({ signedIn: false });
    const user = userEvent.setup();
    render(<App client={client} />);

    await user.type(await screen.findByLabelText(/demo passcode/i), "wrong");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/incorrect passcode/i);

    await user.clear(screen.getByLabelText(/demo passcode/i));
    await user.type(screen.getByLabelText(/demo passcode/i), "right");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    expect(await screen.findByText("What would you like to know?")).toBeInTheDocument();
  });

  it("skips the passcode when the session cookie is still valid", async () => {
    render(<App client={fakeClient({ signedIn: true }).client} />);
    expect(await screen.findByText("Hello from the test.")).toBeInTheDocument();
    expect(screen.queryByLabelText(/demo passcode/i)).not.toBeInTheDocument();
  });

  it("returns to the passcode screen when the session expires mid-chat", async () => {
    const { client } = fakeClient({
      ask: async () => {
        throw new AuthRequiredError();
      },
    });
    render(<App client={client} />);
    await askQuestion();

    expect(await screen.findByLabelText(/demo passcode/i)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/session has expired/i);
  });
});

describe("chat", () => {
  it("shows the answer with citation chips and a sources list", async () => {
    const { client } = fakeClient();
    const user = userEvent.setup();
    render(<App client={client} />);
    await askQuestion();

    const answer = await screen.findByRole("article", { name: "Answer" });
    expect(within(answer).getByText("NSW Cyber Security Policy, p. 28")).toHaveClass("cite");

    await user.click(within(answer).getByText(/sources/i));
    expect(within(answer).getByText("page 28")).toBeVisible();
  });

  it("starts a conversation from a suggested question", async () => {
    const { client, ask } = fakeClient();
    const user = userEvent.setup();
    render(<App client={client} />);

    await user.click(await screen.findByRole("button", { name: /cyber incident reporting requirements/i }));
    await waitFor(() => expect(ask).toHaveBeenCalledOnce());
    expect(ask.mock.calls[0][0]).toMatch(/cyber incident reporting/i);
  });

  it("renders model output inertly, even when it contains HTML or script links", async () => {
    const { client } = fakeClient({
      ask: async (_p, _c, o) => {
        o.onToken?.(
          'Hi <script>window.__pwned = true</script><img src=x onerror="window.__pwned=true"> ' +
            "[click me](javascript:alert(1)) <iframe src='https://evil.example'></iframe>",
        );
      },
    });
    const { container } = render(<App client={client} />);
    await askQuestion();

    const answer = await screen.findByRole("article", { name: "Answer" });
    await waitFor(() => expect(answer).not.toHaveAttribute("aria-busy", "true"));
    expect(container.querySelector("script, img, iframe")).toBeNull();
    expect(container.querySelector('a[href^="javascript"]')).toBeNull();
    expect((window as unknown as { __pwned?: boolean }).__pwned).toBeUndefined();
  });

  it("shows the quota banner when the demo's allowance is used up", async () => {
    const { client } = fakeClient({
      ask: async (_p, _c, o) => {
        o.onToken?.("The demo has reached its free AI usage limit for the moment.");
        o.onMeta?.({ quota_exceeded: true, user_key_used: false });
      },
    });
    render(<App client={client} />);
    await askQuestion();

    expect(await screen.findByRole("note")).toHaveTextContent(/add your own gemini api key/i);
  });

  it("keeps the visitor's own key in this tab only and sends it with questions", async () => {
    const { client, ask } = fakeClient();
    const user = userEvent.setup();
    render(<App client={client} />);

    await user.click(await screen.findByRole("button", { name: /open sidebar/i }));
    await user.click(await screen.findByText("Settings"));
    await user.type(screen.getByLabelText(/your gemini api key/i), "AIza-own-key");
    await user.click(screen.getByRole("button", { name: /save key/i }));
    expect(sessionStorage.getItem("chatgpi.geminiKey")).toBe("AIza-own-key");
    expect(localStorage.getItem("chatgpi.geminiKey")).toBeNull();

    await askQuestion();
    await waitFor(() => expect(ask).toHaveBeenCalled());
    expect(ask.mock.calls[0][2].apiKey).toBe("AIza-own-key");
  });

  it("signing out clears the key and returns to the passcode screen", async () => {
    sessionStorage.setItem("chatgpi.geminiKey", "AIza-own-key");
    const { client } = fakeClient();
    const user = userEvent.setup();
    render(<App client={client} />);

    await user.click(await screen.findByRole("button", { name: /open sidebar/i }));
    await user.click(await screen.findByRole("button", { name: /sign out/i }));
    expect(await screen.findByLabelText(/demo passcode/i)).toBeInTheDocument();
    expect(client.logout).toHaveBeenCalled();
    expect(sessionStorage.getItem("chatgpi.geminiKey")).toBeNull();
  });
});

describe("layout", () => {
  it("starts with the sidebar collapsed and opens and closes it from the header", async () => {
    const user = userEvent.setup();
    render(<App client={fakeClient().client} />);

    const sidebar = await screen.findByLabelText("Conversations and settings");
    expect(sidebar).toHaveAttribute("inert");
    expect(sidebar).not.toHaveClass("open");

    await user.click(screen.getByRole("button", { name: /open sidebar/i }));
    expect(sidebar).toHaveClass("open");
    expect(sidebar).not.toHaveAttribute("inert");

    await user.keyboard("{Escape}");
    expect(sidebar).not.toHaveClass("open");
    expect(sidebar).toHaveAttribute("inert");
  });
});

describe("passcode visibility", () => {
  it("toggles between hidden and visible", async () => {
    const user = userEvent.setup();
    render(<App client={fakeClient({ signedIn: false }).client} />);

    const input = await screen.findByLabelText(/demo passcode/i);
    expect(input).toHaveAttribute("type", "password");

    await user.click(screen.getByRole("button", { name: /show passcode/i }));
    expect(input).toHaveAttribute("type", "text");
    expect(screen.getByRole("button", { name: /hide passcode/i })).toHaveAttribute("aria-pressed", "true");

    await user.click(screen.getByRole("button", { name: /hide passcode/i }));
    expect(input).toHaveAttribute("type", "password");
  });
});
