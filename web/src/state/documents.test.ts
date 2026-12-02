import { describe, expect, it } from "vitest";
import { linkCitations } from "./documents";
import { titleFrom } from "./useChat";

const SEPP = "guide-to-state-environmental-planning-policy-transport-and-infrastructure-2021.pdf";

describe("linkCitations", () => {
  it.each([
    ["[NSW-Cyber-Security-Policy-2023-2024.pdf, Page 28]", "[NSW Cyber Security Policy, p. 28](#cite)"],
    [`[${SEPP}, Page 14, Page 8]`, "[Transport & Infrastructure SEPP Guide, pp. 14, 8](#cite)"],
    [`[${SEPP}, Pages 3-4]`, "[Transport & Infrastructure SEPP Guide, pp. 3-4](#cite)"],
    ["[Risk Management Policy 2023.pdf, Page 6 and 7]", "[Risk Management Policy, pp. 6, 7](#cite)"],
    ["[Risk Management Policy 2023.pdf, p. 5]", "[Risk Management Policy, p. 5](#cite)"],
  ])("turns %s into a chip", (input, expected) => {
    expect(linkCitations(`Text ${input}.`)).toBe(`Text ${expected}.`);
  });

  it("leaves other bracketed text alone", () => {
    expect(linkCitations("See [the guide] and [notes.txt, Page 2].")).toBe("See [the guide] and [notes.txt, Page 2].");
  });
});


describe("titleFrom", () => {
  it("keeps short questions whole", () => {
    expect(titleFrom("What is the cyber policy?")).toBe("What is the cyber policy?");
  });

  it("cuts long questions at a word boundary with an ellipsis", () => {
    const title = titleFrom("Who is responsible for risk management under the Risk Management Policy?");
    expect(title).toBe("Who is responsible for risk management under the Risk…");
    expect(title.length).toBeLessThanOrEqual(61);
  });
});
