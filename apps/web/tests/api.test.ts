import { describe, expect, it } from "vitest";
import { ApiError, buildUrl } from "../src/lib/api";
import { fmtBytes, fmtMs, fmtPct } from "../src/lib/format";

describe("buildUrl", () => {
  it("prefixes the versioned API path and encodes query parameters", () => {
    expect(buildUrl("/documents", { kb_id: "x", q: "a b", empty: "", none: undefined })).toBe("/api/v1/documents?kb_id=x&q=a+b");
    expect(buildUrl("/api/v1/me")).toBe("/api/v1/me");
    expect(buildUrl("/search", { kb_ids: ["a", "b"] })).toBe("/api/v1/search?kb_ids=a&kb_ids=b");
  });
});

describe("ApiError", () => {
  it("keeps code and request id", () => {
    const e = new ApiError(409, "duplicate_document", "exists", { document_id: "d" }, "rid");
    expect(e.status).toBe(409);
    expect(e.code).toBe("duplicate_document");
    expect(e.requestId).toBe("rid");
  });
});

describe("format", () => {
  it("formats bytes, milliseconds and percentages", () => {
    expect(fmtBytes(2048)).toBe("2.0 KB");
    expect(fmtMs(250)).toBe("250 ms");
    expect(fmtMs(2500)).toBe("2.50 s");
    expect(fmtPct(94)).toBe("94.0%");
    expect(fmtPct(null)).toBe("—");
  });
});
