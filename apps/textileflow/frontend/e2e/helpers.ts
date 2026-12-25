import { type Browser, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

export const DATASET = join(process.cwd(), "../../../datasets/synthetic/small");
export type Truth = { filename: string; doc_type: string; injected_issue?: string; fields: Record<string, string> };
export const truth: Truth[] = readFileSync(join(DATASET, "ground_truth/document_fields.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));

/** Digital purchase orders with a given injected issue. */
export const orders = (issue: string) => truth.filter((t) => t.doc_type === "PURCHASE_ORDER" && t.injected_issue === issue && !t.filename.endsWith("png"));

/** A separate browser session, so two people can be signed in at once. */
export async function signIn(browser: Browser, role: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(`${role}@demo.example`);
  await page.getByLabel("Password").fill(process.env.DEMO_PASSWORD!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  return page;
}

export async function upload(page: Page, name: string, content?: string) {
  await page.goto("/documents");
  await page.locator("input[type=file]").setInputFiles(content === undefined ? join(DATASET, "documents", name) : { name, mimeType: "text/plain", buffer: Buffer.from(content) });
  await expect(page).toHaveURL(/\/documents\/\d+$/);
  await expect(page.getByRole("heading", { name: "Order details" })).toBeVisible();
}

/** Press an action, then confirm it in the dialog. */
export async function doAction(page: Page, name: string) {
  await page.getByRole("button", { name, exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name, exact: true }).click();
  await expect(dialog).toBeHidden();
}

/** Confirm every uncertain field that is left. */
export async function confirmAll(page: Page) {
  const confirm = page.getByRole("button", { name: "Confirm", exact: true });
  while (await confirm.count()) {
    const before = await confirm.count();
    await confirm.first().click();
    await expect(confirm).toHaveCount(before - 1);
  }
}
