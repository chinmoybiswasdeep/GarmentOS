import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("a buyer is created and edited, and a new product gets a variant and a bill of materials", async ({ browser }) => {
  const page = await signIn(browser, "merchandiser");
  await page.goto("/catalogue");

  await page.getByRole("button", { name: "New buyer" }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("Code").fill("E2E-B1");
  await dialog.getByLabel("Name").fill("Brightwater Outfitters");
  await dialog.getByLabel("Country").fill("Denmark");
  await dialog.getByLabel("Currency").fill("eur");
  await dialog.getByLabel("Payment terms (days)").fill("45");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog.getByLabel("Currency")).toHaveAttribute("aria-invalid", "true"); // refused next to the field
  await dialog.getByLabel("Currency").fill("EUR");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();
  await page.getByLabel("Buyer name or code").fill("Brightwater");
  await page.getByRole("button", { name: "Edit Brightwater Outfitters" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Payment terms (days)").fill("30");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("row").filter({ hasText: "Brightwater" })).toContainText("30 days");

  await page.getByRole("button", { name: "Products" }).click();
  await page.getByRole("button", { name: "New product" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Style code").fill("ST-E2E1");
  await dialog.getByLabel("Name").fill("E2E fleece hoodie");
  await dialog.getByLabel("Category").selectOption("Hoodie");
  await dialog.getByLabel("Standard minutes per piece").fill("24.5");
  await dialog.getByLabel("List price per piece (USD)").fill("7.20");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();

  await page.getByLabel("Product name or code").fill("ST-E2E1");
  await page.getByRole("button", { name: "ST-E2E1" }).click();
  await page.getByRole("button", { name: "Add variant" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("SKU code").fill("ST-E2E1-NAV-L");
  await dialog.getByLabel("Colour").fill("Navy");
  await dialog.getByLabel("Size").fill("L");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("button", { name: "Navy L" })).toBeVisible();

  await page.getByRole("button", { name: "Change bill of materials" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Material 1").selectOption({ index: 1 });
  await dialog.getByLabel("Quantity per piece 1").fill("0.55");
  await dialog.getByLabel("Wastage 1").fill("0.05");
  await dialog.getByLabel("Reason for the change").fill("First style sheet");
  await dialog.getByRole("button", { name: "Save bill of materials" }).click();
  await expect(page.getByRole("dialog").getByText("+5.0% waste")).toBeVisible();
});

test("procurement records a supplier quotation; a merchandiser cannot", async ({ browser }) => {
  const merchandiser = await signIn(browser, "merchandiser");
  await merchandiser.goto("/suppliers");
  await merchandiser.getByRole("button", { name: "Quotations" }).click();
  await expect(merchandiser.getByRole("button", { name: "New quotation" })).toHaveCount(0);

  const page = await signIn(browser, "procurement.officer");
  await page.goto("/suppliers");
  await page.getByRole("button", { name: "Quotations" }).click();
  await page.getByRole("button", { name: "New quotation" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Supplier", { exact: true }).selectOption({ index: 1 });
  await dialog.getByLabel("Material", { exact: true }).selectOption({ index: 1 });
  await dialog.getByLabel("Unit price").fill("0.0123");
  await dialog.getByLabel("Lead time (days)").fill("9");
  await dialog.getByLabel(/^Minimum order quantity/).fill("500");
  await dialog.getByLabel("Valid until").fill("2027-06-30");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("cell", { name: /USD 0\.0123/ }).first()).toBeVisible();
});
