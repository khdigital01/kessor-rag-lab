import { expect, test, type Page } from "@playwright/test";

/**
 * Learning Lab, Search Lab score explanations and the Ask page (retrieval-only + prompt preview).
 * Uses the seeded synthetic data. Asserts only what was measured live; nothing is sent to any model
 * (LLM_ENABLED=false by default).
 */
const USER = process.env.E2E_USER ?? "manager.dev";
const PASSWORD = process.env.E2E_PASSWORD ?? "";
const SHOTS = "screenshots";

async function signIn(page: Page) {
  await page.goto("/dashboard");
  await page.waitForURL(/\/login/);
  await page.getByTestId("login-username").fill(USER);
  await page.getByTestId("login-password").fill(PASSWORD);
  await page.getByTestId("login-submit").click();
  await page.waitForURL(/\/dashboard/);
}

test("learning lab, search explanations and ask (retrieval only + preview)", async ({ page }) => {
  test.skip(!PASSWORD, "E2E_PASSWORD is not set");
  await signIn(page);
  // Collected after sign-in: the session probe before sign-in returns 401 by design.
  const consoleErrors: string[] = [];
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });

  await test.step("welcome page shows the KESSOR RAG Lab brand and the lab tiles", async () => {
    await page.goto("/");
    await expect(page.getByTestId("welcome")).toBeVisible();
    await expect(page).toHaveTitle(/KESSOR RAG Lab/);
    await expect(page.getByTestId("brand-home")).toContainText("KESSOR RAG Lab");
    await expect(page.getByTestId("brand-edition")).toHaveText("Education Edition");
    await expect(page.getByTestId("brand-footer")).toContainText("KESSOR.NET");
    for (const key of ["tokenizer", "chunking", "embeddings", "hybrid", "masking", "orchestration"]) {
      await expect(page.getByTestId(`welcome-tile-${key}`)).toBeVisible();
    }
    // Planned module: shown, labelled, not a link.
    await expect(page.getByTestId("welcome-tile-orchestration")).toContainText("Planned");
    await expect(page.locator('a[data-testid="welcome-tile-orchestration"]')).toHaveCount(0);
    await page.screenshot({ path: `${SHOTS}/welcome.png`, fullPage: true });
    // A tile deep-links into the matching Learning Lab tab.
    await page.getByTestId("welcome-tile-embeddings").click();
    await page.waitForURL(/\/learning-lab\?tab=embedding/);
    await expect(page.getByTestId("tab-embedding")).toHaveAttribute("aria-selected", "true");
  });

  await test.step("tokenizer inspector shows the real BGE-M3 tokens", async () => {
    await page.goto("/learning-lab");
    await expect(page.getByTestId("learning-lab")).toBeVisible();
    await page.getByTestId("tok-text").fill("MySQL refuses");
    await page.getByTestId("run-tokenize").click();
    await expect(page.getByTestId("tok-count")).toHaveText(/^\d+$/);
    await expect(page.getByTestId("tok-table").locator("tr")).not.toHaveCount(0);
    await expect(page.getByTestId("tok-table")).toContainText("<s>");
    await page.screenshot({ path: `${SHOTS}/learning-lab-tokenizer.png`, fullPage: true });
  });

  await test.step("embedding inspector measures cosine similarity", async () => {
    await page.getByTestId("tab-embedding").click();
    await page.getByTestId("run-embed").click();
    await expect(page.getByTestId("emb-comparison")).toContainText("similarity");
  });

  await test.step("RRF calculator uses live ranks", async () => {
    await page.getByTestId("tab-rrf").click();
    await page.getByTestId("run-rrf").click();
    await expect(page.getByTestId("rrf-table").locator("tbody tr").first()).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/learning-lab-rrf.png`, fullPage: true });
  });

  await test.step("search lab shows both retrievers and the RRF breakdown", async () => {
    await page.goto("/search-lab");
    await page.getByTestId("search-query").fill("ssh connection refused on port 22");
    await page.getByTestId("method-hybrid").check({ force: true });
    await page.getByTestId("run-search").click();
    await expect(page.getByTestId("retrievers")).toContainText("semantic: ran");
    await expect(page.getByTestId("retrievers")).toContainText("keyword: ran");
    await expect(page.getByTestId("why-selected").first()).toBeVisible();
  });

  await test.step("ask in retrieval-only mode returns evidence and no answer", async () => {
    await page.goto("/ask");
    await expect(page.getByTestId("ask-page")).toBeVisible();
    await expect(page.getByTestId("destination-note")).toContainText(/Nothing is sent/);
    await page.getByTestId("ask-question").fill("Customer cannot connect to VPS through SSH");
    await page.getByTestId("ask-submit").click();
    await expect(page.getByTestId("evidence-source").first()).toBeVisible();
    await page.getByTestId("tab-answer").click();
    await expect(page.getByTestId("security-decision")).toContainText("nothing sent outside the platform");
    await page.screenshot({ path: `${SHOTS}/ask-retrieval-only.png`, fullPage: true });
  });

  await test.step("prompt preview shows the payload without transmitting", async () => {
    await page.getByTestId("ask-preview").click();
    await expect(page.getByTestId("preview-panel")).toContainText("nothing was transmitted");
    await expect(page.getByTestId("payload-system")).toContainText("untrusted");
    await expect(page.getByTestId("payload-user")).toContainText("<source id=\"S1\"");
    await page.getByTestId("tab-trace").click();
    await expect(page.getByTestId("trace-stages").first()).toContainText("policy evaluation");
    await page.screenshot({ path: `${SHOTS}/ask-prompt-preview.png`, fullPage: true });
  });

  expect(consoleErrors.filter((e) => !/favicon|Download the React DevTools/i.test(e))).toEqual([]);
});
