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
  // The name starts with what the station shows (its code and count), then its full name (since 24 Dec 2026).
  await page.getByRole("button", { name: /^CUT .*, Cutting$/ }).click();
  await expect(page).toHaveURL(/station=CUT/);
  const row = page.getByRole("row").filter({ hasText: "Rib 1x1, white" });  // the batches list, not the movements
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("CUT");
});

test("a simulation compares manual handling and three dispatch rules on the same seeds, and replays one", async ({ browser }) => {
  const page = await signIn(browser, "logistics.operator");
  await page.goto("/floor/simulation");
  await page.getByLabel("Name").fill("E2E fleet of four");
  await page.getByLabel("Vehicles").fill("4");
  await page.getByLabel("Shift length (hours)").fill("2");
  await page.getByLabel("Seeds").fill("3");
  await page.getByRole("button", { name: "Run simulation" }).click();
  await expect(page.getByRole("heading", { name: "E2E fleet of four" })).toBeVisible();
  await expect(page.getByText("Every request accounted for, in order")).toBeVisible();
  for (const rule of ["FIFO", "NEAREST", "OPTIMISED"]) await expect(page.getByRole("columnheader", { name: `${rule} minus MANUAL` })).toBeVisible();
  await expect(page.getByRole("img", { name: /^Mean wait for a vehicle: MANUAL/ })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Delivered by the due time" })).toBeVisible();

  // The replay reads the simulator's trace: the clock and the vehicles move only when it plays.
  const timer = page.getByRole("timer");
  await expect(timer).toHaveText("0:00:00 of 2:00:00");
  await expect(page.getByText("OPTIMISED, seed 1")).toBeVisible();
  await page.getByRole("button", { name: "Play" }).click();
  await expect(timer).not.toHaveText(/^0:00:0/);
  await page.getByRole("button", { name: "Pause" }).click();
  const paused = await timer.textContent();
  await page.waitForTimeout(400);
  await expect(timer).toHaveText(paused!);
  await page.getByLabel("Simulated time").fill("3600");
  await expect(timer).toHaveText("1:00:00 of 2:00:00");
  await expect(page.getByRole("img", { name: /^Floor map at 1:00:00: vehicle 1 / })).toBeVisible();
  await page.screenshot({ path: "test-results/simulation-replay.png", fullPage: true });
  await page.getByRole("button", { name: "Reset" }).click();
  await expect(timer).toHaveText("0:00:00 of 2:00:00");
  await page.getByLabel("Rule to replay").selectOption("MANUAL");
  await page.getByLabel("Seed to replay").selectOption("2");
  await expect(page.getByText("MANUAL, seed 2")).toBeVisible();
  await expect(page.getByRole("cell", { name: "Person 1" })).toBeVisible();

  await page.getByRole("link", { name: "All simulations" }).click();
  await expect(page.getByRole("link", { name: "E2E fleet of four" })).toBeVisible();
});

test("a transport task is raised, dispatched and reported step by step on a virtual vehicle", async ({ browser }) => {
  const page = await signIn(browser, "logistics.operator");
  await page.goto("/floor");
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Transport tasks" }).click();
  await expect(page.getByRole("heading", { name: "Virtual fleet" })).toBeVisible();
  await page.getByRole("combobox", { name: "From", exact: true }).selectOption("FIN");
  await page.getByRole("combobox", { name: "To", exact: true }).selectOption("QC");
  await page.getByLabel("Note").fill("E2E bundle to final check");
  await page.getByRole("button", { name: "Raise task" }).click();
  const row = page.getByRole("row").filter({ hasText: "FIN" }).filter({ hasText: "QUEUED" }).first();
  await expect(row).toBeVisible();
  const id = (await row.getByRole("cell").first().textContent())!.trim();
  await row.getByLabel(`Vehicle for task ${id}`).selectOption("AGV-02");
  await row.getByRole("button", { name: "Dispatch" }).click();
  const task = page.getByRole("row").filter({ has: page.getByRole("cell", { name: id, exact: true }) });
  await expect(task).toContainText("AGV-02 (chosen)");
  for (const step of ["At pickup", "Loaded", "At destination"]) {
    await task.getByRole("button", { name: step }).click();
    await expect(task.getByRole("button", { name: step })).toHaveCount(0);
  }
  await page.screenshot({ path: "test-results/transport-tasks.png", fullPage: true });
  await task.getByRole("button", { name: "Unloaded" }).click();
  await expect(task).toHaveCount(0);  // no longer open
  const agv = page.getByRole("row").filter({ hasText: "AGV-02" });
  await expect(agv).toContainText("Idle");
  await expect(agv).toContainText("76.9%");  // 80% less 99.4 m to the pickup and 22 m loaded, at 4,000 m a charge
  await expect(agv).toContainText("QC");
  await page.getByLabel("Show").selectOption("completed");
  await expect(task).toContainText("Completed");
});

test("roles see only what they may do on the floor", async ({ browser }) => {
  const merch = await signIn(browser, "merchandiser");
  await merch.goto("/floor/simulation");
  await expect(merch.getByRole("heading", { name: "Transport simulation" })).toBeVisible();
  await expect(merch.getByRole("button", { name: "Run simulation" })).toHaveCount(0);
  await merch.goto("/floor/transport");
  await expect(merch.getByRole("heading", { name: "Task queue" })).toBeVisible();
  await expect(merch.getByRole("button", { name: "Raise task" })).toHaveCount(0);
  await merch.goto("/floor");
  await expect(merch.getByRole("heading", { name: "Floor map" })).toBeVisible();
  await expect(merch.getByRole("button", { name: "Register" })).toHaveCount(0);
  const finance = await signIn(browser, "finance.officer");
  await expect(finance.getByRole("link", { name: "Floor and movements" })).toHaveCount(0);
});
