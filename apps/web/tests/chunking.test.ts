import { describe, expect, it } from "vitest";
import { DEFAULT_CONFIG, MAX_CHUNK_SIZE, coverage, findAll, overlaps, segments, validateConfig } from "../src/lib/chunking";

describe("validateConfig", () => {
  it("accepts the Phase 1 default (heading-aware recursive, 500/80)", () => {
    expect(DEFAULT_CONFIG.strategy).toBe("heading_recursive");
    expect(DEFAULT_CONFIG.chunk_size).toBe(500);
    expect(DEFAULT_CONFIG.chunk_overlap).toBe(80);
    expect(validateConfig(DEFAULT_CONFIG)).toEqual([]);
  });
  it("rejects overlap >= chunk size", () => {
    expect(validateConfig({ ...DEFAULT_CONFIG, chunk_overlap: 500 })).toContain("Overlap must be smaller than chunk size");
  });
  it("rejects non-positive chunk size", () => {
    expect(validateConfig({ ...DEFAULT_CONFIG, chunk_size: 0 })).toContain("Chunk size must be positive");
  });
  it("enforces the embedding model limit", () => {
    expect(validateConfig({ ...DEFAULT_CONFIG, chunk_size: MAX_CHUNK_SIZE + 1, chunk_overlap: 0 }).join()).toMatch(/at most 8064/);
    expect(validateConfig({ ...DEFAULT_CONFIG, chunk_size: MAX_CHUNK_SIZE, chunk_overlap: 0 })).toEqual([]);
  });
  it("validates parent-child sizes", () => {
    const errs = validateConfig({ ...DEFAULT_CONFIG, strategy: "parent_child", parent_chunk_size: 200, child_chunk_size: 300 });
    expect(errs).toContain("Child chunk size must be smaller than parent chunk size");
  });
  it("rejects min size >= chunk size", () => {
    expect(validateConfig({ ...DEFAULT_CONFIG, min_chunk_size: 600 })).toContain("Minimum chunk size must be smaller than chunk size");
  });
});

describe("overlap and coverage", () => {
  const spans = [
    { key: "a", start: 0, end: 100 },
    { key: "b", start: 80, end: 180 },
    { key: "c", start: 200, end: 250 },
  ];
  it("finds overlapping regions between consecutive chunks", () => {
    expect(overlaps(spans)).toEqual([{ start: 80, end: 100, between: ["a", "b"] }]);
  });
  it("computes union coverage", () => {
    expect(coverage(spans, 250)).toBeCloseTo(230 / 250);
    expect(coverage([], 10)).toBe(0);
  });
});

describe("segments", () => {
  it("splits text at anchors and highlight boundaries", () => {
    const segs = segments(100, [50], [20, 60], null);
    expect(segs.map((s) => [s.start, s.end])).toEqual([[0, 20], [20, 50], [50, 60], [60, 100]]);
    expect(segs.filter((s) => s.highlight).map((s) => s.start)).toEqual([20, 50]);
    expect(segs.find((s) => s.start === 50)?.anchor).toBe(true);
  });
  it("covers the whole text exactly once", () => {
    const segs = segments(37, [5, 9, 30], [3, 12], [10, 31]);
    expect(segs[0].start).toBe(0);
    expect(segs[segs.length - 1].end).toBe(37);
    for (let i = 1; i < segs.length; i++) expect(segs[i].start).toBe(segs[i - 1].end);
  });
});

describe("findAll", () => {
  it("is case-insensitive and supports Khmer", () => {
    expect(findAll("SSH ssh Ssh", "ssh")).toHaveLength(3);
    expect(findAll("មិនអាចភ្ជាប់ទៅ VPS តាម SSH បានទេ", "ភ្ជាប់")).toEqual([[6, 12]]);
    expect(findAll("abc", "")).toEqual([]);
  });
});
