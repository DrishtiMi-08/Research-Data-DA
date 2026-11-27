import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { expect, type Page } from "@playwright/test";

const V3 = path.resolve(__dirname, "..", "..");
export const PASSWORD = "e2e test passphrase 1";

function docker(args: string[]): string {
  return execFileSync("docker", ["compose", ...args], { cwd: V3, encoding: "utf-8", maxBuffer: 50 * 1024 * 1024 });
}

/** In development the API prints emails to its log instead of sending them; read the link like a user reads their inbox. */
export async function emailLink(to: string, kind: "verify-email" | "reset-password"): Promise<string> {
  const pattern = new RegExp(`To: ${to.replace(/[.+]/g, "\\$&")}[\\s\\S]*?(http\\S*/${kind}\\?token=[A-Za-z0-9_-]+)`, "g");
  for (let i = 0; i < 30; i++) {
    const matches = [...docker(["logs", "api", "--since", "10m"]).matchAll(pattern)];
    if (matches.length) return matches[matches.length - 1][1];
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`no ${kind} email for ${to} in the API log`);
}

export function uniqueEmail(prefix = "e2e"): string {
  return `${prefix}-${randomUUID().slice(0, 8)}@example.org`;
}

/** Create and verify an account through the UI; ends signed in on the home page. */
export async function signUp(page: Page, email = uniqueEmail()): Promise<string> {
  await page.goto("/signup");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password (at least 10 characters)").fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("Check your email")).toBeVisible();
  await page.goto(await emailLink(email, "verify-email"));
  await expect(page.getByRole("heading", { name: "New search" })).toBeVisible();
  return email;
}

export async function currentUserId(page: Page): Promise<number> {
  const r = await page.request.get("/api/auth/me");
  expect(r.ok()).toBeTruthy();
  return (await r.json()).user.id;
}

const sqlString = (s: string) => `'${s.replace(/'/g, "''")}'`;

/** A finished search owned by the user: one paper that used one small, public Zenodo dataset. */
export function seedCompletedJob(userId: number): { jobId: string; paperTitle: string; datasetName: string } {
  const jobId = randomUUID();
  const paperTitle = "Seeded Paper That Used Glue Test Data";
  const datasetName = "Glue and Glue Testing";
  const url = "https://zenodo.org/records/1766868";
  const sql = `
    INSERT INTO jobs (id, user_id, topic, paper_limit, status, papers_total, papers_done, papers_failed, created_at, finished_at)
      VALUES (${sqlString(jobId)}, ${userId}, 'E2E seeded search', 10, 'completed', 1, 1, 0, now(), now());
    INSERT INTO job_papers (job_id, position, title, authors, year, url, venue, found_by, relevance, abstract, status, text_used, dataset_names)
      VALUES (${sqlString(jobId)}, 0, ${sqlString(paperTitle)}, '["A. Author", "B. Author"]', 2024, ${sqlString(url)}, 'Test Venue',
              'search', 0.81, 'We tested adhesives using the Glue and Glue Testing data.', 'done', 'full text', ${sqlString(JSON.stringify([datasetName]))});
    WITH d AS (
      INSERT INTO datasets (canonical_key, name, aliases, status, source, url, resolved_at)
        VALUES (${sqlString("e2e-" + jobId)}, ${sqlString(datasetName)}, '[]', 'PUBLIC', 'zenodo', ${sqlString(url)}, now())
        RETURNING id)
    INSERT INTO mentions (job_id, dataset_id, paper_title, paper_year, quote)
      SELECT ${sqlString(jobId)}, id, ${sqlString(paperTitle)}, 2024, 'we used the Glue and Glue Testing data' FROM d;`;
  psql(sql);
  return { jobId, paperTitle, datasetName };
}

function psql(sql: string): void {
  docker(["exec", "-T", "postgres", "psql", "-U", "research", "-d", "research", "-v", "ON_ERROR_STOP=1", "-q", "-c", sql]);
}

/** A finished search with one paper that used a RESTRICTED dataset, with the
 * contact data the worker stores (an email printed on the paper's first page). */
export function seedRestrictedJob(userId: number) {
  const jobId = randomUUID();
  const paperTitle = "Quantum-Enhanced Battery Anomaly Detection";
  const datasetName = `CALCE battery data ${jobId.slice(0, 6)}`;
  const contactEmail = "ruairi.defrein@tudublin.ie";
  const contact = {
    authors: [{ name: "Ruairí de Fréin" }],
    emails: [{ email: contactEmail, corresponding: true, where: "first page" }],
    access_phrases: ["upon request"],
  };
  psql(`
    INSERT INTO jobs (id, user_id, topic, paper_limit, status, papers_total, papers_done, papers_failed, created_at, finished_at)
      VALUES (${sqlString(jobId)}, ${userId}, 'E2E restricted search', 10, 'completed', 1, 1, 0, now(), now());
    INSERT INTO job_papers (job_id, position, title, authors, year, found_by, relevance, status, text_used, dataset_names)
      VALUES (${sqlString(jobId)}, 0, ${sqlString(paperTitle)}, '[]', 2025, 'search', 0.9, 'done', 'full text', ${sqlString(JSON.stringify([datasetName]))});
    WITH d AS (
      INSERT INTO datasets (canonical_key, name, aliases, status, source, url, resolved_at)
        VALUES (${sqlString("e2e-" + jobId)}, ${sqlString(datasetName)}, '[]', 'RESTRICTED', 're3data', 'https://calce.umd.edu/battery-data', now())
        RETURNING id)
    INSERT INTO mentions (job_id, dataset_id, paper_title, paper_doi, paper_year, quote, contact)
      SELECT ${sqlString(jobId)}, id, ${sqlString(paperTitle)}, '10.3390/app15179452', 2025, 'we evaluate on CALCE', ${sqlString(JSON.stringify(contact))} FROM d;`);
  return { jobId, paperTitle, datasetName, contactEmail };
}
