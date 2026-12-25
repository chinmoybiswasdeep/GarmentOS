import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("a shortage becomes an approved requisition, and nothing is sent to the supplier", async ({ browser }) => {
  const officer = await signIn(browser, "procurement.officer");
  await officer.goto("/procurement");
  const first = officer.getByRole("row").filter({ has: officer.getByRole("button", { name: "Compare suppliers" }) }).first();
  await expect(first).toBeVisible();
  const code = (await first.getByRole("cell").first().innerText()).split("\n")[0];
  await first.getByRole("button", { name: "Compare suppliers" }).click();
  const dialog = officer.getByRole("dialog");
  await dialog.getByRole("button", { name: "Rank quotations" }).click();
  const top = dialog.getByRole("row").filter({ has: officer.getByRole("button", { name: "Propose" }) }).first();
  await expect(top.getByRole("cell").first()).toHaveText("1");
  await top.getByRole("button", { name: "Propose" }).click();
  const propose = officer.getByRole("dialog", { name: "Propose a requisition" });
  await propose.getByLabel("Reason").fill("Covers open orders for next month");
  await propose.getByRole("button", { name: "Request approval" }).click();
  await expect(officer).toHaveURL(/view=requisitions/);
  const row = officer.getByRole("row").filter({ hasText: code }).first();
  await expect(row).toContainText("Pending");

  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/approvals");
  const card = owner.getByRole("article").filter({ hasText: code }).filter({ hasText: "PR-" }).first();
  await card.getByRole("button", { name: "Approve" }).click();
  await owner.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(card).toHaveCount(0);
  await officer.reload();
  await expect(row).toContainText("Approved");
  await expect(row).toContainText("Not sent by GarmentOS");
});

test("a receipt waits in quarantine until a quality inspector records the inspection", async ({ browser }) => {
  const warehouse = await signIn(browser, "warehouse.operator");
  await warehouse.goto("/procurement?view=receipts");
  await warehouse.getByRole("button", { name: "Record a receipt" }).click();
  const dialog = warehouse.getByRole("dialog");
  const line = dialog.getByLabel("Supplier order line");
  await line.selectOption({ index: 1 });
  await dialog.getByLabel("Quantity received").fill("40");
  await dialog.getByLabel("Batch or roll number").fill("E2E-ROLL-1");
  await dialog.getByRole("button", { name: "Book receipt" }).click();
  await expect(dialog.getByRole("status")).toContainText("booked into quarantine");
  await dialog.getByRole("button", { name: "Close" }).click();
  const row = warehouse.getByRole("row").filter({ hasText: "E2E-ROLL-1" });
  await expect(row).toContainText("Waiting");
  await expect(row.getByRole("button", { name: "Record inspection" })).toHaveCount(0); // not the receiver's call

  const quality = await signIn(browser, "quality.inspector");
  await quality.goto("/procurement?view=receipts");
  const theirs = quality.getByRole("row").filter({ hasText: "E2E-ROLL-1" });
  await theirs.getByRole("button", { name: "Record inspection" }).click();
  const inspect = quality.getByRole("dialog");
  await inspect.getByLabel(/^Accepted/).fill("35");
  await inspect.getByLabel(/^Rejected/).fill("5");
  await inspect.getByLabel("Finding").fill("One roll with a running hole");
  await inspect.getByRole("button", { name: "Record inspection" }).click();
  await expect(theirs).toContainText("Inspected");
  await expect(theirs).toContainText("35");
});
