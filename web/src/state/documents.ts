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

// A page token is a number (optionally a range like 3-4) or a lowercase roman numeral.
const PAGE = String.raw`(?:\d+(?:[-\u2013]\d+)?|[ivxlc]+)`;
const PAGE_LIST = String.raw`${PAGE}(?:\s*(?:,|and|&)\s*${PAGE})*`;
const PAGE_LABEL = String.raw`(?:pages?|pp?\.?)`;
// "[file.pdf, Page 28]", "[file.pdf, Page 14, Page 8]", "[file.pdf, Pages 3-4]", "[file.pdf, p. 5]"
const CITATION_PATTERN = new RegExp(
  String.raw`\[([^\[\]]+?\.pdf)((?:\s*,\s*${PAGE_LABEL}\s*${PAGE_LIST})+)\]`,
  "gi",
);
const PAGE_PATTERN = new RegExp(String.raw`${PAGE_LABEL}\s*(${PAGE_LIST})`, "gi");

/**
 * Rewrites inline citations like "[NSW-Cyber-Security-Policy-2023-2024.pdf, Page 28]" into
 * Markdown links with a "#cite" fragment, which the renderer turns into compact chips.
 */
export function linkCitations(markdown: string): string {
  return markdown.replace(CITATION_PATTERN, (_match, source: string, pagesPart: string) => {
    const pages = [...pagesPart.matchAll(PAGE_PATTERN)]
      .flatMap((m) => m[1].split(/\s*(?:,|and|&)\s*/))
      .map((p) => p.trim())
      .filter((p, i, all) => p && all.indexOf(p) === i);
    const prefix = pages.length > 1 || pages.some((p) => /[-\u2013]/.test(p)) ? "pp." : "p.";
    const label = `${documentTitle(source.trim())}, ${prefix} ${pages.join(", ")}`.replace(/[\[\]]/g, "");
    return `[${label}](#cite)`;
  });
}
