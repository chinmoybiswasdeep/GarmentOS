import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

// FactoryTrack runs for real on its own database; its readers and vehicles are simulated.

test("a logistics operator registers a batch and records a move by hand", async ({ browser }) => {
  const page = await signIn(browser, "logistics.operator");
  await page.getByRole("link", { name: "Floor and movements" }).click();
  await expect(page.getByRole("heading", { name: "Floor map" })).toBeVisible();
  await page.getByLabel("Batch code").fill("E2E-ROLL-7");
  await page.getByLabel("Description").fill("Rib 1x1, white");
  await page.getByLabel("Quantity").fill("9.5");
  await page.getByRole("button", { name: "Register" }).click();
  await expect(page.getByRole("heading", { name: "Batch E2E-ROLL-7" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Registered", exact: true })).toBeVisible();

  await page.getByLabel("To station").selectOption("CUT");
  await page.getByLabel("Reason").fill("Reader at cutting was unplugged");
  await page.getByRole("button", { name: "Record move" }).click();
  await expect(page.getByRole("cell", { name: "Reader at cutting was unplugged" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Recorded by hand" })).toBeVisible();

  // Selecting a station on the map lists only its batches.
  await page.goto("/floor");
  await page.getByRole("button", { name: /^Cutting: / }).click();
  await expect(page).toHaveURL(/station=CUT/);
  const row = page.getByRole("row").filter({ hasText: "Rib 1x1, white" });  // the batches list, not the movements
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("CUT");
});

test("a simulation compares both dispatch rules on the same seeds", async ({ browser }) => {
  const page = await signIn(browser, "logistics.operator");
  await page.goto("/floor/simulation");
  await page.getByLabel("Name").fill("E2E fleet of four");
  await page.getByLabel("Vehicles").fill("4");
  await page.getByLabel("Seeds").fill("3");
  await page.getByRole("button", { name: "Run simulation" }).click();
  await expect(page.getByRole("heading", { name: "E2E fleet of four" })).toBeVisible();
  await expect(page.getByText("Every request accounted for, in order")).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "NEAREST minus FIFO" })).toBeVisible();
  await expect(page.getByRole("img", { name: /^Mean wait for a vehicle: FIFO/ })).toBeVisible();
  await page.getByRole("link", { name: "All simulations" }).click();
  await expect(page.getByRole("link", { name: "E2E fleet of four" })).toBeVisible();
});

test("roles see only what they may do on the floor", async ({ browser }) => {
  const merch = await signIn(browser, "merchandiser");
  await merch.goto("/floor/simulation");
  await expect(merch.getByRole("heading", { name: "Transport simulation" })).toBeVisible();
  await expect(merch.getByRole("button", { name: "Run simulation" })).toHaveCount(0);
  await merch.goto("/floor");
  await expect(merch.getByRole("heading", { name: "Floor map" })).toBeVisible();
  await expect(merch.getByRole("button", { name: "Register" })).toHaveCount(0);
  const finance = await signIn(browser, "finance.officer");
  await expect(finance.getByRole("link", { name: "Floor and movements" })).toHaveCount(0);
});
