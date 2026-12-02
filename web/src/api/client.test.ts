import { afterEach, describe, expect, it, vi } from "vitest";
import { HttpChatClient, readEventStream } from "./client";
import { AuthRequiredError, InvalidPasscodeError, RateLimitedError } from "./types";

function streamOf(...chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      chunks.forEach((c) => controller.enqueue(encoder.encode(c)));
      controller.close();
    },
  });
}

function sse(events: Array<[string, unknown]>): string {
  return events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
}

afterEach(() => vi.unstubAllGlobals());

describe("readEventStream", () => {
  it("parses events split across network chunks", async () => {
    const body = sse([
      ["citations", [{ source: "a.pdf", page: 2 }]],
      ["token", "Hello "],
      ["token", "world"],
      ["done", {}],
    ]);
    const seen: Array<[string, unknown]> = [];
    await readEventStream(streamOf(body.slice(0, 17), body.slice(17, 60), body.slice(60)), (e, d) => seen.push([e, d]));

    expect(seen).toEqual([
      ["citations", [{ source: "a.pdf", page: 2 }]],
      ["token", "Hello "],
      ["token", "world"],
      ["done", {}],
    ]);
  });
});

describe("HttpChatClient", () => {
  it("streams tokens and sends the visitor's own key only as a header", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(streamOf(sse([["citations", []], ["token", "Answer"], ["meta", { mode: "api" }], ["done", {}]])), {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const tokens: string[] = [];
    await new HttpChatClient().ask("What is the policy?", "conv-1", {
      apiKey: "AIza-test-key",
      onToken: (t) => tokens.push(t),
    });

    expect(tokens).toEqual(["Answer"]);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat/stream");
    expect(init.credentials).toBe("same-origin");
    expect(init.headers["X-Gemini-API-Key"]).toBe("AIza-test-key");
    expect(String(url)).not.toContain("AIza");
    expect(init.body).not.toContain("AIza");
  });

  it("maps 401 and 429 to typed errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Please enter the demo passcode." }), { status: 401 }))
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ detail: "Question limit reached." }), { status: 429, headers: { "Retry-After": "120" } }),
        ),
    );
    const client = new HttpChatClient();

    await expect(client.ask("q", "c")).rejects.toBeInstanceOf(AuthRequiredError);
    const limited = await client.ask("q", "c").catch((e) => e);
    expect(limited).toBeInstanceOf(RateLimitedError);
    expect(limited.retryAfterSeconds).toBe(120);
  });

  it("treats a wrong passcode as InvalidPasscodeError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 401 })));
    await expect(new HttpChatClient().login("nope")).rejects.toBeInstanceOf(InvalidPasscodeError);
  });

  it("surfaces a server-side stream error without its details", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(streamOf(sse([["error", { detail: "internal AIzaSECRET" }]])), { status: 200 })),
    );
    const error = await new HttpChatClient().ask("q", "c").catch((e) => e);
    expect(error.message).toBe("Something went wrong. Please try again.");
  });
});
