import ReactMarkdown, { type Components } from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { documentTitle, linkCitations } from "../state/documents";
import { quotaMessage, type Message } from "../state/useChat";
import { LoadingIndicator } from "./LoadingIndicator";

// Model output is untrusted: it is rendered as sanitised Markdown only. Raw HTML is never
// parsed (react-markdown ignores it by default) and rehype-sanitize strips anything unsafe.
const markdownComponents: Components = {
  a({ href, children }) {
    if (href === "#cite") return <span className="cite">{children}</span>;
    const safe = href && /^https?:\/\//i.test(href) ? href : undefined;
    return safe ? (
      <a href={safe} target="_blank" rel="noopener noreferrer nofollow">
        {children}
      </a>
    ) : (
      <span>{children}</span>
    );
  },
  img() {
    return null;
  },
};

export function MessageView({ message }: { message: Message }) {
  if (message.role === "user") {
    return (
      <article className="message user" aria-label="Your question">
        <p>{message.content}</p>
      </article>
    );
  }

  if (message.status === "pending") {
    return (
      <article className="message assistant" aria-label="Answer loading">
        <LoadingIndicator />
      </article>
    );
  }

  const citations = message.citations ?? [];
  return (
    <article
      className={`message assistant ${message.status === "error" ? "error" : ""}`}
      aria-label="Answer"
      aria-busy={message.status === "streaming"}
    >
      <div className="markdown">
        <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeSanitize]} components={markdownComponents}>
          {linkCitations(message.content)}
        </ReactMarkdown>
      </div>

      {quotaMessage(message.meta) && (
        <p className="banner" role="note">
          The demo’s free AI allowance is used up for the moment. You can add your own Gemini API key under{" "}
          <strong>Settings</strong> to keep going.
        </p>
      )}

      {message.status === "done" && citations.length > 0 && (
        <details className="sources">
          <summary>
            Sources <span className="count">{citations.length}</span>
          </summary>
          <ul>
            {citations.map((c) => (
              <li key={`${c.source}-${c.page}`} title={c.source}>
                <span className="doc">{documentTitle(c.source)}</span>
                <span className="page">page {c.page}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}
