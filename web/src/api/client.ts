import {
  ApiError,
  AuthRequiredError,
  InvalidPasscodeError,
  RateLimitedError,
  type AnswerMeta,
  type AskOptions,
  type ChatClient,
  type Citation,
} from "./types";

const JSON_HEADERS = { "Content-Type": "application/json" };
const GENERIC_ERROR = "Something went wrong. Please try again.";

async function detailOf(response: Response, fallback: string): Promise<string> {
  try {
    const body = await response.json();
    return typeof body?.detail === "string" ? body.detail : fallback;
  } catch {
    return fallback;
  }
}

function retryAfter(response: Response): number | null {
  const value = Number(response.headers.get("Retry-After"));
  return Number.isFinite(value) && value > 0 ? value : null;
}

/** Turns a non-2xx response into the matching typed error. */
async function raiseFor(response: Response): Promise<never> {
  if (response.status === 401) throw new AuthRequiredError(await detailOf(response, "Please enter the demo passcode."));
  if (response.status === 429) {
    throw new RateLimitedError(await detailOf(response, "Too many requests. Please try again later."), retryAfter(response));
  }
  if (response.status === 413 || response.status === 422) {
    throw new ApiError("Please keep questions under 1,000 characters.", response.status);
  }
  if (response.status === 400) throw new ApiError(await detailOf(response, GENERIC_ERROR), 400);
  throw new ApiError(GENERIC_ERROR, response.status);
}

/**
 * Parses a server-sent event stream from a fetch body. The backend sends
 * `citations`, `token`, `meta`, `done` and `error` events, each with a JSON payload.
 */
export async function readEventStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: string, data: unknown) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const flush = (block: string) => {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
    }
    if (dataLines.length === 0) return;
    let data: unknown = dataLines.join("\n");
    try {
      data = JSON.parse(data as string);
    } catch {
      // Leave non-JSON data as text.
    }
    onEvent(event, data);
  };

  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      flush(buffer.slice(0, boundary));
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
    }
  }
  if (buffer.trim()) flush(buffer);
}

export class HttpChatClient implements ChatClient {
  constructor(private readonly baseUrl = "/api") {}

  async checkSession(): Promise<boolean> {
    try {
      const response = await fetch(`${this.baseUrl}/session`, { credentials: "same-origin" });
      return response.ok;
    } catch {
      return false;
    }
  }

  async login(passcode: string): Promise<void> {
    const response = await fetch(`${this.baseUrl}/auth`, {
      method: "POST",
      credentials: "same-origin",
      headers: JSON_HEADERS,
      body: JSON.stringify({ passcode }),
    });
    if (response.status === 401) throw new InvalidPasscodeError();
    if (!response.ok) await raiseFor(response);
    // The session lives in an HttpOnly cookie; the token in the body is ignored on purpose.
  }

  async logout(): Promise<void> {
    await fetch(`${this.baseUrl}/logout`, { method: "POST", credentials: "same-origin" }).catch(() => undefined);
  }

  async greeting(): Promise<string> {
    const response = await fetch(`${this.baseUrl}/chat/greeting`, { credentials: "same-origin" });
    if (!response.ok) await raiseFor(response);
    const body = await response.json();
    return String(body.greeting ?? "");
  }

  async ask(prompt: string, conversationId: string, options: AskOptions = {}): Promise<void> {
    const headers: Record<string, string> = { ...JSON_HEADERS, Accept: "text/event-stream" };
    if (options.apiKey) headers["X-Gemini-API-Key"] = options.apiKey;

    const response = await fetch(`${this.baseUrl}/chat/stream`, {
      method: "POST",
      credentials: "same-origin",
      headers,
      body: JSON.stringify({ prompt, conversation_id: conversationId }),
      signal: options.signal,
    });
    if (!response.ok) await raiseFor(response);
    if (!response.body) throw new ApiError(GENERIC_ERROR);

    let failure: string | null = null;
    await readEventStream(response.body, (event, data) => {
      if (event === "citations" && Array.isArray(data)) options.onCitations?.(data as Citation[]);
      else if (event === "token" && typeof data === "string") options.onToken?.(data);
      else if (event === "meta" && data && typeof data === "object") options.onMeta?.(data as AnswerMeta);
      else if (event === "error") failure = GENERIC_ERROR;
    });
    if (failure) throw new ApiError(failure);
  }
}
