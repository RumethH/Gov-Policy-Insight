/** Friendly names for the preloaded policy PDFs, used for citations and suggestions. */
export const DOCUMENT_TITLES: Record<string, string> = {
  "NSW-Cyber-Security-Policy-2023-2024.pdf": "NSW Cyber Security Policy",
  "Risk Management Policy 2023.pdf": "Risk Management Policy",
  "The Cabinet Office and Premier's Department Legislative Compliance Framework March 2023.pdf":
    "Legislative Compliance Framework",
  "guide-to-state-environmental-planning-policy-transport-and-infrastructure-2021.pdf":
    "Transport & Infrastructure SEPP Guide",
  "nsw-climate-change-policy-framework-160618.pdf": "Climate Change Policy Framework",
};

export function documentTitle(source: string): string {
  return DOCUMENT_TITLES[source] ?? source.replace(/\.pdf$/i, "").replace(/[-_]+/g, " ");
}

export const SUGGESTED_QUESTIONS = [
  "What are the cyber incident reporting requirements for NSW agencies?",
  "Who is responsible for risk management under the Risk Management Policy?",
  "What does the NSW Climate Change Policy Framework aim to achieve?",
  "What does the Transport and Infrastructure SEPP simplify for schools and TAFEs?",
  "How must agencies monitor compliance with legislation?",
];

const CITATION_PATTERN = /\[([^\[\]]+?\.pdf),\s*Page\s*([\w-]+)\]/gi;

/**
 * Rewrites inline citations like "[NSW-Cyber-Security-Policy-2023-2024.pdf, Page 28]" into
 * Markdown links with a "#cite" fragment, which the renderer turns into compact chips.
 */
export function linkCitations(markdown: string): string {
  return markdown.replace(CITATION_PATTERN, (_match, source: string, page: string) => {
    const label = `${documentTitle(source.trim())}, p. ${page}`.replace(/[\[\]]/g, "");
    return `[${label}](#cite)`;
  });
}
