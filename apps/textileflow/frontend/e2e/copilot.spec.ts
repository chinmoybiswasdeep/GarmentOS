import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("the record tools answer with their sources and say when the model is off", async ({ browser }, info) => {
  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/copilot");
  await expect(owner.getByText(/need the local model, which is off/)).toBeVisible();
  await owner.getByLabel("Tool").selectOption("material_position");
  await owner.getByLabel("Material code").fill("MAT-001");
  await owner.getByRole("button", { name: "Run tool" }).click();
  const result = owner.locator("section").filter({ hasText: "Tool: Material position" }).first();
  await expect(result.getByText("Shortage", { exact: true })).toBeVisible();
  await expect(result.getByRole("link", { name: "stock ledger MAT-001" })).toHaveAttribute("href", "/inventory");
  await expect(result.getByText(/Shortage = demand/)).toBeVisible();

  await owner.getByLabel("Tool").selectOption("order_status");
  await owner.getByLabel("Order no").fill("PO-0");
  await owner.getByRole("button", { name: "Run tool" }).click();
  await expect(owner.locator("section").filter({ hasText: "Tool: Order status" }).first().getByText("Order PO-0 was not found")).toBeVisible();
  await owner.screenshot({ path: info.outputPath("copilot-tools.png"), fullPage: true });

  const logistics = await signIn(browser, "logistics.operator");
  await logistics.goto("/copilot");
  await expect(logistics.getByLabel("Tool").locator("option", { hasText: "Invoice matching" })).toHaveCount(0);
});
