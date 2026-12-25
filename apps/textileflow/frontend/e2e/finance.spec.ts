import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("finance runs invoice matching and disputes a discrepancy with a reason", async ({ browser }) => {
  const page = await signIn(browser, "finance.officer");
  await page.getByRole("link", { name: "Invoice matching" }).click();
  await page.getByRole("button", { name: "Run matching" }).click();
  await expect(page.getByText("Invoices checked")).toBeVisible();

  const rows = page.locator("tbody tr");
  await expect(rows.first()).toBeVisible();
  const invoice = (await rows.first().getByRole("button").innerText()).trim();
  await rows.first().getByRole("button").click();

  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: `Invoice ${invoice}` })).toBeVisible();
  await expect(dialog.getByText("What does not match")).toBeVisible();
  await expect(dialog.getByText("Goods received")).toBeVisible();
  await expect(dialog.getByText("AI dispute drafts are off in Offline demo mode")).toBeVisible();
  await dialog.getByLabel("Dispute with the supplier").check();
  await dialog.getByLabel("Reason").fill("Billed above the purchase order; credit note requested");
  await dialog.getByRole("button", { name: "Record decision" }).click();
  await expect(dialog.getByText("Billed above the purchase order; credit note requested")).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();

  await page.getByLabel("Search by invoice, PO or supplier").fill(invoice);
  await page.getByLabel("Review").selectOption("DISPUTED");
  await expect(page.getByRole("row").filter({ hasText: invoice }).first()).toContainText("Disputed");
});

test("a merchandiser can read the matching results but cannot run or review them", async ({ browser }) => {
  const page = await signIn(browser, "merchandiser");
  await page.goto("/finance");
  await expect(page.getByRole("heading", { name: "Invoice matching" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Run matching" })).toHaveCount(0);
});
