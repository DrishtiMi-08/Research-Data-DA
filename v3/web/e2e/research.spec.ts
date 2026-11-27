import { expect, test } from "@playwright/test";
import { currentUserId, seedCompletedJob, signUp } from "./helpers";

test("starting a search opens its results page and lists it in history", async ({ page }) => {
  await signUp(page);
  await page.getByLabel("Project keywords or description").fill("quantum machine learning for battery health");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "quantum machine learning for battery health" })).toBeVisible();
  await expect(page.getByTestId("job-status")).toBeVisible();

  await page.getByRole("link", { name: "My searches" }).click();
  await expect(page.getByText("quantum machine learning for battery health")).toBeVisible();
});

test("papers and datasets tabs, then review and confirm a real download", async ({ page }) => {
  await signUp(page);
  const { jobId, paperTitle, datasetName } = seedCompletedJob(await currentUserId(page));
  await page.goto(`/jobs/${jobId}`);

  // Research papers tab
  await expect(page.getByRole("tab", { name: "Research papers (1)" })).toBeVisible();
  const paper = page.getByTestId("paper").first();
  await expect(paper.getByText(paperTitle)).toBeVisible();
  await expect(paper.getByText("full text")).toBeVisible();
  await expect(paper.locator("p", { hasText: "Datasets named:" })).toContainText(datasetName);

  // Datasets tab
  await page.getByRole("tab", { name: /Datasets/ }).click();
  const row = page.getByTestId("dataset-row").filter({ hasText: datasetName });
  await expect(row.getByText("PUBLIC")).toBeVisible();
  const preview = page.getByRole("button", { name: "Preview selected downloads" });
  await expect(preview).toBeDisabled();
  await row.getByRole("checkbox").click();
  await preview.click();

  // Review: metadata only, nothing downloaded yet; confirm needs the acknowledgement.
  const card = page.getByTestId("preview-card");
  await expect(card.getByText(/zenodo: 1 files/)).toBeVisible();
  await expect(card.getByText(/license: cc-zero/)).toBeVisible();
  const confirm = page.getByRole("button", { name: "Confirm download" });
  await expect(confirm).toBeDisabled();
  await page.getByRole("checkbox", { name: "I have reviewed" }).click();
  await confirm.click();

  const progress = page.getByTestId("download-progress");
  await expect(progress.getByText("completed")).toBeVisible({ timeout: 60_000 });
  await expect(progress.getByText(/66 KB downloaded/)).toBeVisible();

  await page.getByRole("link", { name: "Downloads" }).click();
  await expect(page).toHaveURL(/\/downloads$/);
  await expect(page.getByRole("listitem").filter({ hasText: datasetName })).toContainText("completed");
});

test("another user cannot open someone else's search", async ({ page, browser }) => {
  await signUp(page);
  const { jobId } = seedCompletedJob(await currentUserId(page));

  const otherContext = await browser.newContext();
  const other = await otherContext.newPage();
  await signUp(other);
  await other.goto(`/jobs/${jobId}`);
  await expect(other.getByText("Search not found.")).toBeVisible();
  await otherContext.close();
});
