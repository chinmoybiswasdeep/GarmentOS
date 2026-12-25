import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("material leaves quarantine only when someone with quality rights approves", async ({ browser }) => {
  const warehouse = await signIn(browser, "warehouse.operator");
  // A material with free stock that no other browser test touches (MAT-003 is the adjustment test's).
  const materials: any[] = await (await warehouse.request.get("/api/v1/inventory/materials")).json();
  const code = materials.filter((m) => Number(m.available) > 50 && m.code !== "MAT-003").at(-1).code;
  await warehouse.goto("/inventory");
  const row = warehouse.getByRole("row").filter({ hasText: code });
  const quarantined = () => row.getByRole("cell").nth(6);

  const start = await quarantined().innerText();
  await row.getByLabel(`Action for ${code}`).selectOption("transfer");
  let dialog = warehouse.getByRole("dialog");
  await dialog.getByLabel(/^Quantity/).fill("7");
  await dialog.getByLabel("Reason").fill("Shade bars across the roll");
  await dialog.getByRole("button", { name: "Move to quarantine" }).click();
  await expect(dialog.getByRole("status")).toContainText("can leave only through");
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(quarantined()).not.toHaveText(start); // the table reloads after the dialog closes
  const held = await quarantined().innerText();

  await row.getByLabel(`Action for ${code}`).selectOption("dispose");
  dialog = warehouse.getByRole("dialog");
  await dialog.getByLabel("Decision").selectOption("RELEASE");
  await dialog.getByLabel(/^Quantity/).fill("7");
  await dialog.getByLabel("Reason").fill("Reinspected under daylight, within shade band");
  await dialog.getByRole("button", { name: "Request approval" }).click();
  await expect(dialog.getByText("Stock has not changed yet")).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(quarantined()).toHaveText(held);

  const quality = await signIn(browser, "quality.inspector");
  await quality.goto("/approvals");
  const card = quality.getByRole("article").filter({ hasText: "Release 7" }).filter({ hasText: code });
  await card.getByRole("button", { name: "Approve" }).click();
  await quality.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(card).toHaveCount(0);

  await warehouse.reload();
  await expect(quarantined()).not.toHaveText(held);
  await warehouse.goto("/inventory?view=dispositions");
  await expect(warehouse.getByRole("row").filter({ hasText: code }).first()).toContainText("Posted");
});
