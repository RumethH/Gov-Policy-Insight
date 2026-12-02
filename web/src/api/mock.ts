import { InvalidPasscodeError, type AskOptions, type ChatClient } from "./types";

const MOCK_PASSCODE = "nsw-policy-demo";

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });

/**
 * Offline stand-in for the backend, for UI work without Python or an API key.
 * Enable with VITE_USE_MOCK=true.
 */
export class MockChatClient implements ChatClient {
  private authenticated = false;

  async checkSession() {
    return this.authenticated;
  }

  async login(passcode: string) {
    await sleep(300);
    if (passcode !== MOCK_PASSCODE) throw new InvalidPasscodeError();
    this.authenticated = true;
  }

  async logout() {
    this.authenticated = false;
  }

  async greeting() {
    return "Hello, I'm chatGPI (mock mode). Ask me about NSW Government policies.";
  }

  async ask(prompt: string, _conversationId: string, options: AskOptions = {}) {
    await sleep(600, options.signal);
    options.onCitations?.([
      { source: "NSW-Cyber-Security-Policy-2023-2024.pdf", page: 28 },
      { source: "Risk Management Policy 2023.pdf", page: 6 },
    ]);
    const answer =
      `This is a **mock answer** to: _${prompt}_\n\n` +
      "- Agencies must report cyber incidents to Cyber Security NSW " +
      "[NSW-Cyber-Security-Policy-2023-2024.pdf, Page 28].\n" +
      "- Risk management responsibilities sit with the agency's Secretary " +
      "[Risk Management Policy 2023.pdf, Page 6].";
    for (const word of answer.split(" ")) {
      await sleep(25, options.signal);
      options.onToken?.(word + " ");
    }
    options.onMeta?.({ mode: "mock" });
  }
}
