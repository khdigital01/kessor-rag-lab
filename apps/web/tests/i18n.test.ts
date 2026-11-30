import { describe, expect, it } from "vitest";
import { KM, translate } from "../src/lib/i18n";

describe("i18n", () => {
  it("falls back to English for unknown keys", () => {
    expect(translate("km", "Some untranslated label")).toBe("Some untranslated label");
    expect(translate("en", "Dashboard")).toBe("Dashboard");
  });
  it("translates navigation and statuses to Khmer", () => {
    for (const key of ["Dashboard", "Chunking Studio", "Search Lab", "Evaluation", "indexed", "review_required", "approved", "failed"]) {
      expect(KM[key], key).toBeTruthy();
      expect(translate("km", key)).not.toBe(key);
    }
  });
  it("Khmer strings contain Khmer script", () => {
    const khmer = /[ក-៿]/;
    for (const [k, v] of Object.entries(KM)) expect(khmer.test(v), k).toBe(true);
  });
  it("interpolates variables", () => {
    expect(translate("en", "Hello {name}", { name: "Sokha" })).toBe("Hello Sokha");
  });
});
