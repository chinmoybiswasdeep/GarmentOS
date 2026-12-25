import { expect, type Page, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { signIn } from "./helpers";

/** With E2E_SHOTS set to a folder, save a full-page picture for review. */
const shot = async (page: Page, name: string) => { if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true }); };

// The Control Tower's pages read each application's API as the signed-in person. These tests run with all
// three applications up, on their own databases.

test("the overview shows each application's own figures, and the navigation is grouped", async ({ browser }) => {
  const owner = await signIn(browser, "factory.owner");
  const floor = owner.getByRole("region", { name: "FactoryTrack" });
  await expect(floor.getByText("Batches on hold on the floor")).toBeVisible();
  await expect(floor.getByText(/Simulated readers and virtual vehicles\. Read/)).toBeVisible();
  const quality = owner.getByRole("region", { name: "VisionQC" });
  await expect(quality.getByText("Inspections waiting for a person")).toBeVisible();
  await shot(owner, "control-overview");
  for (const [group, link] of [["Commercial", "Orders"], ["Operations", "Inventory"], ["Quality", "Fabric inspection"], ["Intelligence", "Ask the records"], ["Administration", "Health"]]) {
    await expect(owner.getByRole("group", { name: group }).getByRole("link", { name: link, exact: true })).toBeVisible();
  }
});

test("health reports every service as checked, and devices that never reported as unknown", async ({ browser }) => {
  const owner = await signIn(browser, "factory.owner");
  await owner.getByRole("link", { name: "Health" }).click();
  for (const app of ["TextileFlow", "FactoryTrack", "VisionQC"]) {
    await expect(owner.getByRole("row").filter({ hasText: app }).first().getByText("Ready")).toBeVisible();
  }
  // No simulator runs in this test, so no reader has reported: never shown as working.
  const devices = owner.getByRole("table").filter({ hasText: "Last report" });
  await expect(devices.getByText("Online")).toHaveCount(0);
  await expect(devices.getByText("Never seen").first()).toBeVisible();
  await shot(owner, "control-health");
});

test("an order's timeline lists its history and links to each record", async ({ browser }) => {
  const merch = await signIn(browser, "merchandiser");
  await merch.goto("/orders");
  await merch.getByRole("row").nth(1).getByRole("link").first().click();
  await expect(merch.getByRole("heading", { level: 1 })).toContainText(" for ");
  const orderNo = (await merch.getByRole("heading", { level: 1 }).textContent())!.split(" ")[0];
  await merch.getByRole("main").getByRole("link", { name: "Timeline" }).click();
  await expect(merch).toHaveURL(new RegExp(`/timeline\\?order=${orderNo}$`));
  await expect(merch.getByRole("heading", { name: `Order ${orderNo}` })).toBeVisible();
  await expect(merch.getByText("Not everything could be read")).toHaveCount(0);
  const first = merch.getByRole("listitem").filter({ hasText: orderNo }).first();
  await expect(first).toContainText("TextileFlow");
  await shot(merch, "control-timeline");
  await merch.getByRole("link", { name: "Open the order" }).click();
  await expect(merch.getByRole("heading", { level: 1 })).toContainText(orderNo);
});

test("an alert is acknowledged, then resolved with a note, by someone allowed to", async ({ browser }) => {
  const viewer = await signIn(browser, "merchandiser");
  await viewer.goto("/alerts");
  await expect(viewer.getByRole("heading", { name: "Alerts" })).toBeVisible();
  await expect(viewer.getByRole("button", { name: "Acknowledge" })).toHaveCount(0);

  const manager = await signIn(browser, "production.manager");
  await manager.goto("/alerts");
  const alert = manager.getByRole("listitem").filter({ has: manager.getByRole("button", { name: "Acknowledge" }) }).first();
  const text = (await alert.getByRole("link").first().textContent())!;
  await alert.getByRole("button", { name: "Acknowledge" }).click();
  const same = manager.getByRole("listitem").filter({ hasText: text }).first();
  await expect(same).toContainText("Acknowledged by Demo Production Manager");
  await same.getByRole("button", { name: "Resolve…" }).click();
  await shot(manager, "control-alerts");
  await same.getByLabel("How was it resolved?").fill("ok");
  await same.getByRole("button", { name: "Mark resolved" }).click();
  await expect(same.getByRole("alert")).toContainText("Say in a few words how it was resolved");
  await same.getByLabel("How was it resolved?").fill("Checked on the floor and cleared");
  await same.getByRole("button", { name: "Mark resolved" }).click();
  await expect(manager.getByRole("listitem").filter({ hasText: text })).toHaveCount(0);
  await manager.getByLabel("Show").selectOption("all");
  await expect(manager.getByRole("listitem").filter({ hasText: text }).first()).toContainText("Checked on the floor and cleared");
});

test("an export downloads a CSV of what the person may read", async ({ browser }) => {
  const auditor = await signIn(browser, "read.only.auditor");
  await auditor.goto("/audit");
  const [download] = await Promise.all([auditor.waitForEvent("download"), auditor.getByRole("link", { name: /Download the latest/ }).click()]);
  expect(download.suggestedFilename()).toBe("audit.csv");
  const body = readFileSync((await download.path())!, "utf8");
  expect(body.split("\n")[0].trim()).toBe("at_utc,who,action,entity_type,entity_id,correlation_id");
  await auditor.goto("/finance");
  await expect(auditor.getByRole("link", { name: "Download matches (CSV)" })).toBeVisible();
});
