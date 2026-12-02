import { useEffect, useState } from "react";

const STEPS = [
  "Searching the policy documents…",
  "Ranking the most relevant passages…",
  "Writing a grounded answer…",
  "Checking the answer for personal details…",
];

export function LoadingIndicator() {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500);
    return () => clearInterval(timer);
  }, []);

  const step = STEPS[Math.min(Math.floor(elapsed / 2), STEPS.length - 1)];
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="dots" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      <span>{step}</span>
      {elapsed >= 6 && (
        <span className="muted small block">
          The first question after a quiet spell takes a few extra seconds while the server starts.
        </span>
      )}
    </div>
  );
}
