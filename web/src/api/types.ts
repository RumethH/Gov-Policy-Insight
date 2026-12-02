export interface Citation {
  source: string;
  page: number | string;
}

export interface AnswerMeta {
  mode?: string;
  quota_exceeded?: boolean;
  user_key_used?: boolean;
  fallback_model?: boolean;
}

export interface StreamHandlers {
  onCitations?: (citations: Citation[]) => void;
  onToken?: (token: string) => void;
  onMeta?: (meta: AnswerMeta) => void;
}

export interface AskOptions extends StreamHandlers {
  apiKey?: string;
  signal?: AbortSignal;
}

export interface ChatClient {
  /** True if the browser's session cookie is still valid. */
  checkSession(): Promise<boolean>;
  login(passcode: string): Promise<void>;
  logout(): Promise<void>;
  greeting(): Promise<string>;
  /** Streams an answer. Resolves when the stream completes. */
  ask(prompt: string, conversationId: string, options?: AskOptions): Promise<void>;
}

/** The session is missing or expired: show the passcode screen. */
export class AuthRequiredError extends Error {
  constructor(message = "Please enter the demo passcode.") {
    super(message);
    this.name = "AuthRequiredError";
  }
}

export class RateLimitedError extends Error {
  constructor(message: string, readonly retryAfterSeconds: number | null) {
    super(message);
    this.name = "RateLimitedError";
  }
}

export class InvalidPasscodeError extends Error {
  constructor() {
    super("Incorrect passcode.");
    this.name = "InvalidPasscodeError";
  }
}

/** Any other failure, with a message that is safe to show the visitor. */
export class ApiError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
    this.name = "ApiError";
  }
}
