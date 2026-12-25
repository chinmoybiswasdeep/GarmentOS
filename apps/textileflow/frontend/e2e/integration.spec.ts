import { expect, type Page, test } from "@playwright/test";
import { join } from "node:path";
import { signIn } from "./helpers";

// The three applications on their own databases, joined only by signed events that the relay delivers over
// HTTP. Nothing here writes to another application's data: each step uses that application's own screens.
const FABRIC = join(process.cwd(), "../../../datasets/synthetic/fabric/images/test/jersey-r17-003.png");

/** Reload until the text appears: events arrive a moment after the change that caused them. */
async function eventually(page: Page, check: () => Promise<void>) {
  await expect(async () => { await page.reload(); await check(); }).toPass({ timeout: 30_000, intervals: [500, 1000] });
}

test("a person's rejection in inspection puts the batch on hold on the floor and on its order", async ({ browser }) => {
  const merch = await signIn(browser, "merchandiser");
  await merch.goto("/orders");
  await merch.getByRole("row").nth(1).getByRole("link").first().click();
  await expect(merch.getByRole("heading", { name: "On the floor" })).toBeVisible();
  const orderUrl = merch.url();
  const orderNo = (await merch.getByRole("heading", { level: 1 }).textContent())!.split(" ")[0];

  const logistics = await signIn(browser, "logistics.operator");
  await logistics.goto("/floor");
  await logistics.getByLabel("Batch code").fill("E2E-ROLL-9");
  await logistics.getByLabel("Description").fill("Single jersey, black");
  await logistics.getByLabel("Quantity").fill("18.5");
  await logistics.getByLabel("Order").fill(orderNo);
  await logistics.getByRole("button", { name: "Register" }).click();
  await expect(logistics.getByRole("heading", { name: "Batch E2E-ROLL-9" })).toBeVisible();

  // TextileFlow learns of the batch from FactoryTrack's event.
  await eventually(merch, () => expect(merch.getByRole("cell", { name: "E2E-ROLL-9" })).toBeVisible({ timeout: 1000 }));

  const manager = await signIn(browser, "production.manager");
  await manager.goto("/quality");
  await manager.locator("input[type=file]").setInputFiles(FABRIC);
  await manager.getByLabel("Batch or roll").fill("e2e-roll-9");
  await manager.getByRole("button", { name: "Inspect" }).click();
  await expect(manager.getByRole("heading", { name: /Inspection \d+/ })).toBeVisible();
  const inspection = manager.url();

  const inspector = await signIn(browser, "quality.inspector");
  await inspector.goto(inspection);
  await inspector.getByLabel("Reject").check();
  await inspector.getByLabel("Reason").fill("Hold this roll");
  await inspector.getByRole("button", { name: "Record decision" }).click();
  await expect(inspector.getByText("Hold this roll")).toBeVisible();

  // FactoryTrack holds the batch because a person rejected it ...
  await logistics.goto("/floor/batches/E2E-ROLL-9");
  await eventually(logistics, () => expect(logistics.getByRole("alert")).toContainText("On hold", { timeout: 1000 }));
  // ... and tells TextileFlow, which shows the hold and the decision on the order.
  await merch.goto(orderUrl);
  await eventually(merch, () => expect(merch.getByRole("alert")).toContainText("One batch is on hold", { timeout: 1000 }));
  const result = merch.getByRole("row").filter({ hasText: "E2E-ROLL-9" }).filter({ hasText: "Rejected" });
  await expect(result).toHaveCount(1);

  // Only an explicit release, by someone with quality rights, lifts the hold.
  await logistics.goto("/floor/batches/E2E-ROLL-9");
  await expect(logistics.getByRole("heading", { name: "Release the hold" })).toHaveCount(0);
  await inspector.goto("/floor/batches/E2E-ROLL-9");
  await inspector.getByLabel("Why it may be used").fill("Hole cut out, rest of the roll checked");
  await inspector.getByRole("button", { name: "Release" }).click();
  await expect(inspector.getByRole("alert")).toHaveCount(0);
  await merch.goto(orderUrl);
  await eventually(merch, () => expect(merch.getByText("Hold released: Hole cut out, rest of the roll checked")).toBeVisible({ timeout: 1000 }));
});

test("TextileFlow decides once on a floor registration and FactoryTrack shows the decision", async ({ browser }) => {
  // A roll of a catalogue material that no goods receipt carries: the floor cannot create stock, so TextileFlow
  // rejects the observation, and both applications say why.
  const floor = await signIn(browser, "logistics.operator");
  await floor.goto("/floor");
  await floor.getByLabel("Batch code").fill("E2E-ROLL-POST");
  await floor.getByLabel("Description").fill("Single jersey, unreceived");
  await floor.getByLabel("Quantity").fill("12");
  await floor.getByRole("textbox", { name: "Material", exact: true }).fill("MAT-005");
  await floor.getByRole("button", { name: "Register" }).click();
  await expect(floor.getByRole("heading", { name: "Batch E2E-ROLL-POST" })).toBeVisible();
  await eventually(floor, async () => {
    const row = floor.getByRole("row").filter({ hasText: "Registered" });
    await expect(row).toContainText("Rejected");
    await expect(row).toContainText("No goods receipt of MAT-005 carries batch number E2E-ROLL-POST");
  });
  await floor.screenshot({ path: "test-results/floor-posting.png", fullPage: true });

  const warehouse = await signIn(browser, "warehouse.operator");
  await warehouse.goto("/inventory?view=floor");
  const row = warehouse.getByRole("row").filter({ hasText: "E2E-ROLL-POST" });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("Rejected");
  await expect(row).toContainText("Record the receipt in Procurement");
});

test("a rejected roll is held on the floor and moved to quarantine in the ledger once", async ({ browser }) => {
  // Journey B, the stock part: a received roll of a material in stock is rejected in inspection.
  const warehouse = await signIn(browser, "warehouse.operator");
  const materials = async () => Object.fromEntries((await (await warehouse.request.get("/api/v1/inventory/materials")).json()).map((m: any) => [m.code, m]));
  const before = await materials();
  const receipts = (await (await warehouse.request.get("/api/v1/procurement/receipts?size=100")).json()).items;
  const roll = receipts.find((g: any) => g.uom === "KG" && Number(before[g.material]?.raw) >= 5 && /^[A-Z0-9][A-Z0-9-]{2,39}$/.test(g.batch_no));
  expect(roll, "a received roll of a fabric (kilograms) with stock in RAW").toBeTruthy();

  const logistics = await signIn(browser, "logistics.operator");
  await logistics.goto("/floor");
  await logistics.getByLabel("Batch code").fill(roll.batch_no);
  await logistics.getByLabel("Description").fill("Received roll");
  await logistics.getByLabel("Quantity").fill("5");
  await logistics.getByRole("textbox", { name: "Material", exact: true }).fill(roll.material);
  await logistics.getByRole("button", { name: "Register" }).click();
  await expect(logistics.getByRole("heading", { name: `Batch ${roll.batch_no}` })).toBeVisible();

  const manager = await signIn(browser, "production.manager");
  await manager.goto("/quality");
  await manager.locator("input[type=file]").setInputFiles(FABRIC);
  await manager.getByLabel("Batch or roll").fill(roll.batch_no);
  await manager.getByRole("button", { name: "Inspect" }).click();
  await expect(manager.getByRole("heading", { name: /Inspection \d+/ })).toBeVisible();
  const inspector = await signIn(browser, "quality.inspector");
  await inspector.goto(manager.url());
  await inspector.getByLabel("Reject").check();
  await inspector.getByLabel("Reason").fill("Holes along the selvedge");
  await inspector.getByRole("button", { name: "Record decision" }).click();
  await expect(inspector.getByText("Holes along the selvedge")).toBeVisible();

  // TextileFlow moves the five kilograms to quarantine once, and says so.
  await warehouse.goto("/inventory?view=floor");
  await warehouse.getByLabel("Decision").selectOption("POSTED");
  await eventually(warehouse, async () => {
    await warehouse.getByLabel("Decision").selectOption("POSTED");
    const held = warehouse.getByRole("row").filter({ hasText: roll.batch_no });
    await expect(held).toHaveCount(1, { timeout: 1000 });
    await expect(held).toContainText(`Held at WH-RAW`);
    await expect(held).toContainText(`Moved 5`);
  });
  await warehouse.screenshot({ path: "test-results/floor-quarantine.png", fullPage: true });
  const after = await materials();
  expect(Number(after[roll.material].quarantine) - Number(before[roll.material].quarantine)).toBe(5);
  expect(Number(after[roll.material].raw) - Number(before[roll.material].raw)).toBe(-5);

  // Releasing it on the floor does not take it out of quarantine: that needs an approved disposition.
  await inspector.goto(`/floor/batches/${roll.batch_no}`);
  await inspector.getByLabel("Why it may be used").fill("Holes cut out, rest of the roll checked");
  await inspector.getByRole("button", { name: "Release" }).click();
  await expect(inspector.getByRole("alert")).toHaveCount(0);
  await warehouse.goto("/inventory?view=floor");
  await eventually(warehouse, async () => {
    await warehouse.getByLabel("Decision").selectOption("NO_EFFECT");
    await expect(warehouse.getByRole("row").filter({ hasText: roll.batch_no }).filter({ hasText: "Released at" })).toContainText("until a release disposition is approved", { timeout: 1000 });
  });
  expect(Number((await materials())[roll.material].quarantine)).toBe(Number(after[roll.material].quarantine));
});

test("a roll split on the floor keeps its total, and the stock owner answers that its ledger is unchanged", async ({ browser }) => {
  const logistics = await signIn(browser, "logistics.operator");
  await logistics.goto("/floor/batches/ROLL-24002");
  await expect(logistics.getByRole("heading", { name: "Made from and became" })).toBeVisible();
  await logistics.getByLabel("Quantity 1 (KG)").fill("10");
  await logistics.getByLabel("Quantity 2 (KG)").fill("6.15");
  await expect(logistics.getByText("Stays under ROLL-24002: 6.000 KG.")).toBeVisible();
  await logistics.getByLabel("What was done").fill("Cut into two rolls for the sample room");
  await logistics.getByRole("button", { name: "Record split" }).click();
  const became = logistics.locator("div").filter({ has: logistics.getByRole("heading", { name: "Became" }) }).last();
  await expect(became.getByRole("link", { name: "ROLL-24002-A" })).toBeVisible();
  await expect(became.getByRole("link", { name: "ROLL-24002-B" })).toBeVisible();
  const line = logistics.getByRole("row").filter({ hasText: "Split at WH-RAW" });
  await expect(line).toContainText("6.000 KG");
  // TextileFlow keeps material by location, not by label: it answers that nothing moves in the ledger.
  await eventually(logistics, () => expect(logistics.getByRole("row").filter({ hasText: "Split at WH-RAW" })).toContainText("No effect", { timeout: 1000 }));
  await expect(logistics.getByRole("row").filter({ hasText: "Split at WH-RAW" })).toContainText("not by label");
  await logistics.screenshot({ path: "test-results/genealogy-split.png", fullPage: true });
  // The form offers labels no batch has yet.
  await expect(logistics.getByLabel("New label 1")).toHaveValue("ROLL-24002-C");

  await logistics.getByRole("link", { name: "ROLL-24002-A" }).first().click();
  await expect(logistics.getByRole("heading", { name: "Batch ROLL-24002-A" })).toBeVisible();
  const from = logistics.locator("div").filter({ has: logistics.getByRole("heading", { name: "Made from" }) }).last();
  await expect(from.getByRole("link", { name: "ROLL-24002" })).toBeVisible();
  await expect(logistics.getByRole("cell", { name: "Made here" })).toBeVisible();

  await logistics.goto("/floor");
  await expect(logistics.getByRole("heading", { name: "Genealogy" })).toBeVisible();
  await expect(logistics.getByText("Consistent", { exact: true })).toBeVisible();

  // Someone who may only read sees the lineage but cannot change it.
  const merch = await signIn(browser, "merchandiser");
  await merch.goto("/floor/batches/ROLL-24002");
  await expect(merch.getByRole("heading", { name: "Quantity, line by line" })).toBeVisible();
  await expect(merch.getByRole("heading", { name: "Change what this batch is" })).toHaveCount(0);
});

test("the reconciliation reads all three applications and reports each check", async ({ browser }) => {
  const owner = await signIn(browser, "factory.owner");
  await owner.getByRole("link", { name: "Reconciliation" }).click();
  await expect(owner.getByRole("heading", { name: "Reconciliation", level: 1 })).toBeVisible();
  const sources = owner.locator("section").filter({ has: owner.getByRole("heading", { name: "Sources" }) });
  for (const name of ["TextileFlow", "FactoryTrack", "VisionQC"]) {
    await expect(sources.getByRole("listitem").filter({ hasText: name })).toContainText("Read");
  }
  const checks = owner.locator("section").filter({ has: owner.getByRole("heading", { name: "Checks" }) }).getByRole("row");
  await expect(checks).toHaveCount(9);
  await expect(checks.filter({ hasText: "Unavailable" })).toHaveCount(0);
  await owner.screenshot({ path: "test-results/reconciliation.png", fullPage: true });

  const merch = await signIn(browser, "merchandiser");
  await expect(merch.getByRole("link", { name: "Reconciliation" })).toHaveCount(0);
});
