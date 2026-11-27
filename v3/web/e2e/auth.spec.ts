import { expect, test } from "@playwright/test";
import { emailLink, PASSWORD, signUp, uniqueEmail } from "./helpers";

test("sign-up form validates before sending", async ({ page }) => {
  await page.goto("/signup");
  await page.getByLabel("Email").fill("not-an-email");
  await page.getByLabel("Password (at least 10 characters)").fill("short");
  await page.getByLabel("Confirm password").fill("different");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("enter a valid email address")).toBeVisible();
  await expect(page.getByText("at least 10 characters", { exact: true })).toBeVisible();
  await expect(page.getByText("passwords don't match")).toBeVisible();
});

test("sign up, verify by email, sign out, and sign back in", async ({ page }) => {
  const email = await signUp(page);
  await expect(page.getByRole("navigation").getByText(email)).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).first().click();
  await expect(page).toHaveURL(/\/login/);

  // Protected pages send signed-out visitors to sign in, then back where they were going.
  await page.goto("/jobs");
  await expect(page).toHaveURL(/\/login\?next=%2Fjobs/);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("wrong password!!");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("invalid email or password")).toBeVisible();
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(page.getByRole("heading", { name: "My searches" })).toBeVisible();
});

test("an unverified account cannot sign in", async ({ page }) => {
  const email = uniqueEmail("unverified");
  await page.goto("/signup");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password (at least 10 characters)").fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("Check your email")).toBeVisible();

  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(/verify your email first/)).toBeVisible();
});

test("forgot password: reset by email, old password stops working", async ({ page, browser }) => {
  const email = await signUp(page);
  const other = await browser.newPage();
  await other.goto("/forgot-password");
  await other.getByLabel("Email").fill(email);
  await other.getByRole("button", { name: "Send reset link" }).click();
  await expect(other.getByText(/reset link is on its way/)).toBeVisible();

  await other.goto(await emailLink(email, "reset-password"));
  const newPassword = "a fresh e2e passphrase";
  await other.getByLabel("New password", { exact: true }).fill(newPassword);
  await other.getByLabel("Confirm new password").fill(newPassword);
  await other.getByRole("button", { name: "Set new password" }).click();
  await expect(other).toHaveURL(/\/login\?reset=1/);

  // The first browser's session was signed out everywhere by the reset.
  await page.goto("/jobs");
  await expect(page).toHaveURL(/\/login/);

  await other.getByLabel("Email").fill(email);
  await other.getByLabel("Password").fill(PASSWORD);
  await other.getByRole("button", { name: "Sign in" }).click();
  await expect(other.getByText("invalid email or password")).toBeVisible();
  await other.getByLabel("Password").fill(newPassword);
  await other.getByRole("button", { name: "Sign in" }).click();
  await expect(other.getByRole("heading", { name: "New search" })).toBeVisible();
});
