import { expect, test } from "@playwright/test";
import { currentUserId, PASSWORD, seedRestrictedJob, signUp } from "./helpers";

const PURPOSE = "I am predicting EV battery health with hybrid quantum machine learning.";

test("request access: contacts from the paper, a draft, mail links, marked sent, private to its owner", async ({ page, browser }) => {
  await signUp(page);
  const { jobId, datasetName, contactEmail } = seedRestrictedJob(await currentUserId(page));
  await page.goto(`/jobs/${jobId}`);
  await page.getByRole("tab", { name: /Datasets/ }).click();
  const row = page.getByTestId("dataset-row").filter({ hasText: datasetName });
  await expect(row.getByText("RESTRICTED")).toBeVisible();
  await row.getByRole("button", { name: `Request access to ${datasetName}` }).click();

  // Contacts are the addresses printed in the paper, with where they came from.
  const panel = page.getByTestId("request-access");
  const contacts = panel.getByTestId("contact-emails");
  await expect(contacts).toContainText(contactEmail);
  await expect(contacts).toContainText("corresponding author");
  await expect(contacts).toContainText("from the first page");
  await expect(panel.getByText(/available “upon request”/)).toBeVisible();

  const create = panel.getByRole("button", { name: "Create draft" });
  await expect(create).toBeDisabled();
  await panel.getByRole("radio", { name: contactEmail }).check();
  await panel.getByLabel("Your name").fill("Alex Researcher");
  await panel.getByLabel("Affiliation (optional)").fill("Example University");
  await panel.getByLabel("What you will use the data for").fill(PURPOSE);
  await create.click();

  // The draft: editable, never sent by the site, handed to the user's own mail.
  const editor = panel.getByTestId("draft-editor");
  await expect(editor.getByTestId("draft-status")).toHaveText("draft");
  await expect(editor.getByText("This site never sends email.")).toBeVisible();
  const body = editor.getByLabel("Message");
  await expect(body).toHaveValue(/^Dear authors,/);
  await expect(body).toHaveValue(new RegExp(PURPOSE));
  await body.fill(`${await body.inputValue()}\nP.S. edited in the browser`);

  const gmail = new URL((await editor.getByRole("link", { name: "Open in Gmail" }).getAttribute("href"))!);
  expect(gmail.origin).toBe("https://mail.google.com");
  expect(gmail.searchParams.get("to")).toBe(contactEmail);
  expect(gmail.searchParams.get("su")).toBe(`Request for access to ${datasetName}`);
  expect(gmail.searchParams.get("body")).toContain("P.S. edited in the browser");
  const mailto = (await editor.getByRole("link", { name: "Open in mail app" }).getAttribute("href"))!;
  expect(mailto.startsWith(`mailto:${contactEmail}?subject=`)).toBeTruthy();

  await editor.getByRole("button", { name: "I sent it" }).click();
  await expect(editor.getByTestId("draft-status")).toHaveText("sent");

  // Listed on the requests page with the edit saved.
  await page.getByRole("link", { name: "Access requests" }).click();
  const item = page.getByTestId("request-item").filter({ hasText: datasetName });
  await expect(item).toContainText("sent");
  await item.locator("summary").click();
  await expect(item.getByLabel("Message")).toHaveValue(/P\.S\. edited in the browser/);
  const draftId = (await (await page.request.get("/api/access-requests")).json()).requests[0].id;

  // Another account sees none of it.
  const otherContext = await browser.newContext();
  const other = await otherContext.newPage();
  await signUp(other);
  await other.goto("/requests");
  await expect(other.getByText("No requests yet.")).toBeVisible();
  expect((await other.request.get(`/api/access-requests/${draftId}`)).status()).toBe(404);
  expect((await other.request.get(`/api/jobs/${jobId}/datasets/1/contacts`)).status()).toBe(404);
  await otherContext.close();
});

test("AI search suggestions are off unless ticked, and the privacy page explains why", async ({ page }) => {
  await signUp(page);
  const optIn = page.getByRole("checkbox", { name: /Use AI to suggest extra search phrases/ });
  await expect(optIn).not.toBeChecked();
  await expect(page.getByText(/your project description is sent to Google Gemini/)).toBeVisible();
  await page.getByRole("link", { name: "privacy", exact: true }).click();
  await expect(page.getByRole("heading", { name: "What leaves this server, and to whom" })).toBeVisible();
  await expect(page.getByText("Send email to authors for you.", { exact: false })).toBeVisible();
});

test("deleting a search removes it from history", async ({ page }) => {
  await signUp(page);
  const { jobId } = seedRestrictedJob(await currentUserId(page));
  await page.goto(`/jobs/${jobId}`);
  await page.getByRole("button", { name: "Delete this search…" }).click();
  await page.getByRole("button", { name: "Delete search" }).click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(page.getByText("No searches yet.")).toBeVisible();
  await page.goto(`/jobs/${jobId}`);
  await expect(page.getByText("Search not found.")).toBeVisible();
});

test("deleting the account signs out and the login stops working", async ({ page }) => {
  const email = await signUp(page);
  await page.getByRole("link", { name: "Account" }).click();
  await page.getByRole("button", { name: "Delete my account…" }).click();
  const confirm = page.getByRole("button", { name: "Permanently delete" });
  await expect(confirm).toBeDisabled();
  await page.getByLabel(/to confirm/).fill("delete my account");
  await page.getByLabel("Your password").fill("not my password");
  await confirm.click();
  await expect(page.getByText("password is incorrect")).toBeVisible();

  await page.getByLabel("Your password").fill(PASSWORD);
  await confirm.click();
  await expect(page).toHaveURL(/\/privacy\?deleted=1$/);
  await expect(page.getByRole("status")).toContainText("Your account and all its data have been deleted");
  expect((await page.request.get("/api/auth/me")).status()).toBe(401);

  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("invalid email or password")).toBeVisible();
});
