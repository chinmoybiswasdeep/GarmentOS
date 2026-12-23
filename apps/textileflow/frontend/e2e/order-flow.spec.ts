import { expect, test } from "@playwright/test";
import { confirmAll, doAction, orders, signIn, upload } from "./helpers";

/** A purchase order small enough for the seeded stock, copied from a real catalogue line. */
function smallOrder(ref: string, sku?: string) {
  const f = orders("none")[0].fields;
  const amount = (Number(f["lines.1.unit_price"]) * 10).toFixed(2);
  return `Purchase Order\nPO Number: ${ref}\nBuyer: ${f.buyer_name}\nOrder Date: 2026-12-14\nDelivery Date: 2027-03-20\nCurrency: ${f.currency}\n` +
    `Line | SKU | Color | Size | Quantity | Unit Price | Amount\n1 | ${sku ?? f["lines.1.sku_code"]} | ${f["lines.1.color"]} | ${f["lines.1.size"]} | 10 | ${f["lines.1.unit_price"]} | ${amount}\nOrder Total: ${amount}\n`;
}

test("a purchase order goes from upload to shipment", async ({ browser }) => {
  const merchandiser = await signIn(browser, "merchandiser");
  await upload(merchandiser, "flow.txt", smallOrder("E2E-FLOW"));
  await expect(merchandiser.getByText("What this order needs from stock")).toBeVisible();
  await merchandiser.getByRole("button", { name: "Send for approval" }).click();
  await expect(merchandiser.getByText("Approval pending").first()).toBeVisible();

  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/approvals");
  await owner.getByRole("article").filter({ hasText: "E2E-FLOW" }).getByRole("link", { name: "Review the record" }).click();
  await expect(owner.getByRole("heading", { name: "flow.txt" })).toBeVisible(); // the list has Approve buttons too
  await doAction(owner, "Approve");
  await owner.getByRole("link", { name: /^Open PO-/ }).click();
  await expect(owner.getByRole("heading", { level: 1 })).toContainText("PO-");
  const url = owner.url();

  await merchandiser.goto(url);
  await doAction(merchandiser, "Check and reserve materials");
  await expect(merchandiser.getByText("Production ready").first()).toBeVisible();

  const manager = await signIn(browser, "production.manager");
  await manager.goto(url);
  for (const action of ["Start production", "Finish production", "Pass quality control", "Finish packing"]) await doAction(manager, action);
  const logistics = await signIn(browser, "logistics.operator");
  await logistics.goto(url);
  await expect(logistics.getByText("Gross margin")).toHaveCount(0);
  await doAction(logistics, "Ship");
  await expect(logistics.getByText("Shipped", { exact: true }).first()).toBeVisible();
});

test("an unknown SKU is blocked, corrected and then accepted", async ({ browser }) => {
  const page = await signIn(browser, "merchandiser");
  await upload(page, "recover.txt", smallOrder("E2E-RECOVER", "ST-9999-BLK-M"));
  await expect(page.getByText("This SKU is not in the catalogue")).toBeVisible();
  await expect(page.getByRole("button", { name: /to check$/ })).toBeDisabled();
  await page.getByLabel("Line 1 SKU").fill(orders("none")[0].fields["lines.1.sku_code"]);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("This SKU is not in the catalogue")).toHaveCount(0);
  await page.getByText("Source and 1 correction").click();
  await expect(page.getByText("Read as: ST-9999-BLK-M")).toBeVisible();
  await page.getByRole("button", { name: "Send for approval" }).click();
  await expect(page.getByText("Approval pending").first()).toBeVisible();
});

test("a generated PDF is read, and uploading it twice is refused", async ({ browser }) => {
  const page = await signIn(browser, "merchandiser");
  const doc = orders("none").find((t) => t.filename.endsWith("pdf"))!;
  await upload(page, doc.filename);
  await expect(page.getByLabel("Buyer reference")).toHaveValue(doc.fields.buyer_po_ref);
  await confirmAll(page);
  await expect(page.getByRole("button", { name: "Send for approval" })).toBeEnabled();
  await page.goto("/documents");
  await page.locator("input[type=file]").setInputFiles(`../../../datasets/synthetic/small/documents/${doc.filename}`);
  await expect(page.getByText("already uploaded")).toBeVisible();
  await page.getByRole("link", { name: "Open the existing document" }).click();
  await expect(page.getByLabel("Buyer reference")).toHaveValue(doc.fields.buyer_po_ref);
});
