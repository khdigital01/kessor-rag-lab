import { expect, test, type Page } from "@playwright/test";

/**
 * Phase 1 acceptance scenario (synthetic data): upload the synthetic ExampleCloud VPS troubleshooting
 * PDF, inspect and change chunking, edit and approve chunks, embed with the local BGE-M3 model,
 * publish, search, compare methods, delete, and verify the deleted content is no longer retrieved.
 */
const USER = process.env.E2E_USER ?? "manager.dev";
const PASSWORD = process.env.E2E_PASSWORD ?? "";
const FIXTURE = "/fixtures/documents/vps-troubleshooting.pdf";
const QUERY = "Customer cannot connect to VPS through SSH.";
const SHOTS = "screenshots";

async function searchInKb(page: Page, kbName: string) {
  await page.goto("/search-lab");
  await expect(page.getByTestId("search-lab")).toBeVisible();
  await page.getByTestId("search-query").fill(QUERY);
  await page.getByTestId(`kb-option-${kbName}`).check();
}

test("acceptance: upload → chunk → review → embed → publish → search → delete", async ({ page }) => {
  test.skip(!PASSWORD, "E2E_PASSWORD is not set");
  const kbName = `E2E acceptance ${Date.now()}`;
  let kbId = "";
  let docId = "";

  await test.step("1. sign in with a local username and password", async () => {
    await page.goto("/dashboard");
    await page.waitForURL(/\/login/);
    await expect(page.getByTestId("local-login-form")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/login.png` });
    await page.getByTestId("login-username").fill(USER);
    await page.getByTestId("login-password").fill("not-the-password");
    await page.getByTestId("login-submit").click();
    await expect(page.getByTestId("login-form-error")).toBeVisible();
    await page.getByTestId("login-password").fill(PASSWORD);
    await page.getByTestId("login-submit").click();
    await page.waitForURL(/\/dashboard/);
    await expect(page.getByTestId("dashboard")).toBeVisible();
    await expect(page.getByTestId("health-database")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/dashboard.png`, fullPage: true });
  });

  await test.step("2. create a knowledge base", async () => {
    await page.goto("/knowledge-bases");
    await page.getByTestId("new-kb").click();
    await page.getByTestId("kb-name").fill(kbName);
    await page.getByTestId("create-kb-submit").click();
    const link = page.getByRole("link", { name: kbName });
    await expect(link).toBeVisible();
    kbId = ((await link.getAttribute("href")) ?? "").split("/").pop() ?? "";
    expect(kbId).toMatch(/^[0-9a-f-]{36}$/);
  });

  await test.step("3. upload the synthetic VPS troubleshooting PDF", async () => {
    await page.goto(`/documents/upload?kb=${kbId}`);
    await expect(page.getByTestId("upload-kb")).toHaveValue(kbId);
    await page.getByTestId("upload-file").setInputFiles(FIXTURE);
    await expect(page.getByTestId("upload-selected")).toContainText("vps-troubleshooting.pdf");
    await page.getByTestId("upload-title").fill("E2E VPS Troubleshooting Guide (synthetic)");
    await page.getByTestId("upload-submit").click();
    await page.waitForURL(/\/documents\/[0-9a-f-]{36}$/);
    docId = page.url().split("/").pop() ?? "";
  });

  await test.step("4. wait for scanning, extraction and draft chunking", async () => {
    await expect(page.getByTestId("document-status")).toHaveAttribute("data-status", "review_required", { timeout: 300_000 });
    await page.getByTestId("tab-text").click();
    await expect(page.getByTestId("document-text")).toContainText("SSH Connection Failure");
  });

  await test.step("5. open Chunking Studio and preview chunks", async () => {
    await page.goto(`/chunking-studio?document=${docId}`);
    await expect(page.getByTestId("chunking-studio")).toBeVisible();
    await expect(page.getByTestId("chunk-card").first()).toBeVisible();
    await page.getByTestId("preview-chunks").click();
    await expect(page.getByTestId("preview-banner")).toBeVisible();
    await expect(page.getByTestId("chunk-card").first()).toBeVisible();
    await page.getByTestId("chunk-card").first().locator("button").first().click();
    await expect(page.getByTestId("chunk-highlight").first()).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/chunking-studio.png`, fullPage: true });
  });

  await test.step("6. change chunk size and overlap, preview again, regenerate the draft", async () => {
    await page.getByTestId("cfg-size").fill("200");
    await page.getByTestId("cfg-overlap").fill("40");
    await expect(page.getByTestId("config-errors")).toHaveCount(0);
    await page.getByTestId("preview-chunks").click();
    await expect(page.getByTestId("preview-banner")).toBeVisible();
    // The banner is already visible from step 5: wait until the new 200-token preview has replaced it.
    await expect
      .poll(async () => {
        const tokens = await page.getByTestId("chunk-tokens").allTextContents();
        return tokens.length ? Math.max(...tokens.map((t) => parseInt(t, 10))) : Infinity;
      }, { timeout: 30_000 })
      .toBeLessThanOrEqual(200);
    await page.getByTestId("regenerate").click();
    await expect(page).toHaveURL(/set=[0-9a-f-]{36}/);
    await expect(page.getByTestId("preview-banner")).toHaveCount(0);
    await expect(page.getByTestId("set-status")).toHaveAttribute("data-status", "draft");
  });

  await test.step("7. edit one chunk (new revision)", async () => {
    const card = page.getByTestId("chunk-card").first();
    await card.locator("button").first().click();
    await card.getByTestId("chunk-edit").click();
    const editor = card.getByTestId("chunk-editor");
    const original = await editor.inputValue();
    await editor.fill(`${original}\n\nReviewed in the E2E acceptance test.`);
    await card.getByTestId("chunk-save").click();
    await expect(page.getByTestId("chunk-card").first().getByTestId("chunk-review")).toHaveAttribute("data-status", "edited");
  });

  await test.step("8. approve all chunks", async () => {
    await page.getByTestId("approve-all").click();
    await expect(page.locator('[data-testid="chunk-card"][data-review="pending"], [data-testid="chunk-card"][data-review="edited"]')).toHaveCount(0);
  });

  await test.step("9. generate local embeddings and publish the searchable version", async () => {
    await page.getByTestId("publish").click();
    await expect(page.getByTestId("set-status")).toHaveAttribute("data-status", "published", { timeout: 600_000 });
    await expect(page.getByTestId("studio-doc-status")).toHaveAttribute("data-status", "indexed", { timeout: 60_000 });
  });

  await test.step("10. Search Lab finds the SSH troubleshooting chunk", async () => {
    await searchInKb(page, kbName);
    await page.getByTestId("method-hybrid").check({ force: true });
    await page.getByTestId("run-search").click();
    const hit = page.locator(`[data-testid="search-result"][data-document-id="${docId}"]`).filter({ has: page.getByTestId("result-heading").filter({ hasText: "SSH" }) });
    await expect(hit.first()).toBeVisible();
    await expect(page.getByTestId("timings")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/search-lab.png`, fullPage: true });
  });

  await test.step("11. open the source document from a result", async () => {
    await page.locator(`[data-testid="search-result"][data-document-id="${docId}"]`).first().getByTestId("open-source-document").click();
    await page.waitForURL(new RegExp(`/documents/${docId}$`));
    await expect(page.getByTestId("document-detail")).toBeVisible();
  });

  await test.step("12. compare retrieval methods", async () => {
    await searchInKb(page, kbName);
    await page.getByTestId("compare-methods").click();
    await expect(page.getByTestId("compare-panel")).toBeVisible();
    for (const m of ["vector", "keyword", "hybrid"]) await expect(page.getByTestId(`compare-column-${m}`)).toBeVisible();
    await expect(page.getByTestId("compare-column-vector").getByTestId("search-result").first()).toBeVisible();
  });

  await test.step("13. delete the document", async () => {
    await page.goto(`/documents/${docId}`);
    await page.getByTestId("delete-document").click();
    await expect(page.getByTestId("confirm-dialog")).toBeVisible();
    await page.getByTestId("confirm-button").click();
    await page.waitForURL(/\/documents$/);
  });

  await test.step("14. deleted content is no longer retrieved", async () => {
    await searchInKb(page, kbName);
    await page.getByTestId("run-search").click();
    await expect(page.getByTestId("results-panel")).toBeVisible();
    await expect(page.locator(`[data-testid="search-result"][data-document-id="${docId}"]`)).toHaveCount(0);
  });
});
