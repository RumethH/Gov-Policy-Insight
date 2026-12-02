import { useState, type FormEvent } from "react";
import { InvalidPasscodeError, RateLimitedError, type ChatClient } from "../api/types";
import { EyeIcon, EyeOffIcon } from "./Icons";

interface Props {
  client: ChatClient;
  onAuthenticated: () => void;
  notice?: string;
}

export function PasscodeScreen({ client, onAuthenticated, notice }: Props) {
  const [passcode, setPasscode] = useState("");
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!passcode.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await client.login(passcode.trim());
      onAuthenticated();
    } catch (err) {
      if (err instanceof InvalidPasscodeError) setError("Incorrect passcode. Check the README for access details.");
      else if (err instanceof RateLimitedError) setError("Too many attempts. Please wait a few minutes and try again.");
      else setError("The service can't be reached right now. Please try again shortly.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="gate">
      <form className="gate-card glass" onSubmit={submit} aria-labelledby="gate-title">
        <h1 id="gate-title" className="wordmark large">
          chatGPI
        </h1>
        <p className="gate-subtitle">Ask questions about NSW Government policies and get answers with page-level citations.</p>
        {notice && (
          <p className="notice" role="status">
            {notice}
          </p>
        )}
        <label htmlFor="passcode">Demo passcode</label>
        <div className="password-field">
          <input
            id="passcode"
            name="passcode"
            type={visible ? "text" : "password"}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            autoFocus
            value={passcode}
            onChange={(e) => setPasscode(e.target.value)}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? "passcode-error" : undefined}
            maxLength={200}
            placeholder="Enter passcode"
          />
          <button
            type="button"
            className="icon-button reveal"
            onClick={() => setVisible((v) => !v)}
            aria-label={visible ? "Hide passcode" : "Show passcode"}
            aria-pressed={visible}
            aria-controls="passcode"
          >
            {visible ? <EyeOffIcon /> : <EyeIcon />}
          </button>
        </div>
        {error && (
          <p id="passcode-error" className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="primary" disabled={submitting || !passcode.trim()}>
          {submitting ? "Checking…" : "Continue"}
        </button>
        <p className="fineprint">
          Answers come from 5 public NSW policy documents. Personal details are removed from answers, but please don’t
          type personal information into your questions.
        </p>
      </form>
    </main>
  );
}
