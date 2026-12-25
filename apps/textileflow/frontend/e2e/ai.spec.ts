import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

// These run in OFFLINE_DEMO mode: search uses the local embedding model, and nothing calls a language model.

test("finance searches the handbook and is told that model answers are off", async ({ browser }) => {
  const page = await signIn(browser, "finance.officer");
  await page.getByRole("link", { name: "Handbook" }).click();
  await expect(page.getByText("Answers written by the model are off in Offline demo mode")).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask" })).toHaveCount(0);
  await page.getByLabel("Question").fill("When are suppliers paid?");
  await page.getByRole("button", { name: "Search only" }).click();
  await expect(page.getByText("[fin-7] Payment terms")).toBeVisible();
  await expect(page.getByRole("cell", { name: "Accounts payable and invoice matching policy" })).toBeVisible();
});

test("the warehouse cannot find finance sections, even when asking for them", async ({ browser }) => {
  const page = await signIn(browser, "warehouse.operator");
  await page.goto("/handbook");
  await page.getByLabel("Question").fill("What price tolerance applies to supplier invoices?");
  await page.getByRole("button", { name: "Search only" }).click();
  await expect(page.getByRole("heading", { name: "Best matching sections" })).toBeVisible();
  await expect(page.getByText(/\[fin-\d\]/)).toHaveCount(0);
  await expect(page.getByRole("cell", { name: "Accounts payable and invoice matching policy" })).toHaveCount(0);
});

test("the AI runs page says that model runs are off", async ({ browser }) => {
  const page = await signIn(browser, "finance.officer");
  await page.getByRole("link", { name: "AI runs" }).click();
  await expect(page.getByRole("heading", { name: "AI runs" })).toBeVisible();
  await expect(page.getByText("Model runs are off in Offline demo mode")).toBeVisible();
});
