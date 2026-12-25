import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("a production plan compares three methods, needs the owner's approval, and is then released", async ({ browser }, info) => {
  const manager = await signIn(browser, "production.manager");
  await manager.goto("/planning");
  await manager.getByRole("button", { name: "Make a plan" }).click();
  const dialog = manager.getByRole("dialog", { name: "Make a production plan" });
  await dialog.getByLabel("Solver time limit (seconds)").fill("2");
  await dialog.getByRole("button", { name: "Add downtime" }).click();
  await dialog.getByLabel("Line", { exact: true }).selectOption("LINE-01");
  await dialog.getByRole("button", { name: "Make plan" }).click();
  await expect(manager).toHaveURL(/plan=\d+/, { timeout: 20_000 });

  const compared = manager.getByRole("region", { name: "Methods compared" }).or(manager.locator("section").filter({ hasText: "Methods compared" }));
  for (const name of ["Optimised (CP-SAT)", "Earliest due date", "First in, first out"]) await expect(compared.getByRole("button", { name })).toBeVisible();
  await expect(compared.getByText("broken", { exact: false }).filter({ hasText: /^\d+ broken$/ })).toHaveCount(0);
  await expect(manager.locator("section").filter({ hasText: "Sewing lines:" })).toBeVisible();
  await expect(manager.locator("section").filter({ hasText: "Order schedule:" }).getByRole("row").nth(1)).toBeVisible();
  const planNo = (await manager.getByRole("heading", { level: 2 }).filter({ hasText: /^PLAN-/ }).innerText()).trim();
  await expect(manager.getByRole("button", { name: "Release plan" })).toHaveCount(0); // not approved yet
  await manager.screenshot({ path: info.outputPath("planning-proposed.png"), fullPage: true });

  await compared.getByRole("button", { name: "Earliest due date" }).click();
  await expect(manager.locator("section").filter({ hasText: "Order schedule: Earliest due date" })).toBeVisible();

  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/approvals");
  const card = owner.getByRole("article").filter({ hasText: planNo }).first();
  await card.getByRole("button", { name: "Approve" }).click();
  await owner.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(card).toHaveCount(0);

  await manager.reload();
  await manager.getByRole("button", { name: "Release plan" }).click();
  await expect(manager.getByText(/^Released by /)).toBeVisible();
  await manager.goto("/planning");
  await manager.screenshot({ path: info.outputPath("planning-list.png") });
});
