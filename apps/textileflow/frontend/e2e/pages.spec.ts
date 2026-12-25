import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("a stock adjustment waits for a second person", async ({ browser }) => {
  const warehouse = await signIn(browser, "warehouse.operator");
  await warehouse.goto("/inventory");
  const row = warehouse.getByRole("row").filter({ hasText: "MAT-003" });
  const before = await row.getByRole("cell").nth(2).innerText();
  await row.getByLabel("Action for MAT-003").selectOption("adjust");
  const dialog = warehouse.getByRole("dialog");
  await dialog.getByLabel(/^Quantity/).fill("1000");
  await dialog.getByLabel("Reason").fill("Recount found two rolls");
  await dialog.getByRole("button", { name: "Request adjustment" }).click();
  await expect(dialog.getByText("Stock has not changed yet")).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(row.getByRole("cell").nth(2)).toHaveText(before);

  const manager = await signIn(browser, "production.manager");
  await manager.goto("/approvals");
  const card = manager.getByRole("article").filter({ hasText: "Adjust MAT-003" });
  await card.getByRole("button", { name: "Approve" }).click();
  await manager.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(card).toHaveCount(0);
  await warehouse.reload();
  await expect(row.getByRole("cell").nth(2)).not.toHaveText(before);
});

test("an order can be entered by hand and amended", async ({ browser }) => {
  const page = await signIn(browser, "merchandiser");
  await page.goto("/orders/new");
  await page.getByLabel("Buyer", { exact: true }).selectOption({ index: 1 });
  await page.getByLabel("Buyer reference").fill("E2E-MANUAL");
  await page.getByLabel("Delivery date").fill("2027-04-01");
  await page.getByRole("button", { name: /^ST-0001/ }).click();
  await page.getByRole("button", { name: /^Add / }).first().click();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("PO-");
  await page.getByRole("button", { name: "Amend" }).click();
  await page.getByLabel(/^Quantity of/).fill("250");
  await page.getByLabel("Reason").fill("Buyer raised the quantity");
  await page.getByRole("button", { name: "Save amendment" }).click();
  await expect(page.getByText("Line 1 quantity: 100 to 250")).toBeVisible();
});

test("every page renders without errors, on desktop and phone", async ({ browser }) => {
  const page = await signIn(browser, "factory.owner");
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  for (const width of [1360, 390]) {
    await page.setViewportSize({ width, height: 900 });
    for (const path of ["/", "/orders", "/orders/42", "/orders/new", "/documents", "/approvals", "/inventory", "/inventory?view=movements", "/inventory?view=counts", "/inventory?view=finished", "/suppliers", "/catalogue", "/finance", "/finance?review=&issue=DUPLICATE_INVOICE", "/quality", "/quality/model", "/floor", "/floor/simulation", "/floor/batches/ROLL-24001", "/handbook", "/ai", "/audit"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(page.getByText("Loading…")).toHaveCount(0);
      await expect(page.getByRole("alert").filter({ hasText: /./ })).toHaveCount(0);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `${path} at ${width}px scrolls sideways`).toBeLessThanOrEqual(0);
    }
  }
  expect(problems).toEqual([]);
});

test("signed-out visitors are sent to sign in", async ({ page }) => {
  await page.goto("/orders");
  await expect(page).toHaveURL(/\/login$/);
});
