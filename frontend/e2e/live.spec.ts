import { expect, test } from "@playwright/test";

// Post-deploy smoke test for any deployment (no assumptions about which companies are loaded):
// E2E_BASE_URL=https://filinglens.vercel.app npm run test:live
test.describe.configure({ mode: "serial" });

test("pages load and the API is reachable", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Research tool, not investment advice").first()).toBeVisible();
  for (const path of ["/evals", "/about"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  }
});

test("an example question gets a cited answer, and a citation opens its source", async ({ page }) => {
  test.setTimeout(150_000); // free-tier cold start (~1 min) + a real LLM
  await page.goto("/research");
  const example = page.getByRole("button", { name: /revenue|profit|margin/i }).first();
  await expect(example).toBeVisible({ timeout: 60_000 });
  await example.click();

  const answer = page.getByRole("article", { name: "Answer" });
  await expect(answer).toBeVisible({ timeout: 120_000 });
  await expect(answer.getByText(/verified|No numbers to verify/i).first()).toBeVisible();
  await answer
    .getByRole("button", { name: /^Source 1:/ })
    .first()
    .click();
  await expect(page.getByRole("dialog")).toContainText(/page \d+ of \d+/);
});

test("advice is refused", async ({ page }) => {
  await page.goto("/research?q=" + encodeURIComponent("Should I buy this stock?"));
  await expect(page.getByRole("status").filter({ hasText: /investment advice|buy or sell/i })).toBeVisible({
    timeout: 120_000,
  });
});
