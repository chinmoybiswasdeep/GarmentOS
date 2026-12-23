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
