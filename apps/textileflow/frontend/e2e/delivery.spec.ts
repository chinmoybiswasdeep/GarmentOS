import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

// Each application's outbox, read through its own API. Replaying a dead event is covered by the API tests
// (apps/*/tests/test_delivery.py): the browser tests cannot make the relay give up without editing a database.

test("an administrator sees how every application's events are delivered", async ({ browser }) => {
  const admin = await signIn(browser, "administrator");
  await admin.getByRole("link", { name: "Event delivery" }).click();
  await expect(admin.getByRole("heading", { name: "Event delivery" })).toBeVisible();
  for (const name of ["TextileFlow", "VisionQC", "FactoryTrack"]) {
    await expect(admin.getByRole("heading", { name, exact: true })).toBeVisible();
  }
  await expect(admin.getByText("Median delivery time").first()).toBeVisible();
  await admin.screenshot({ path: "test-results/delivery.png", fullPage: true });
});

test("delivery is offered only to roles that may read it", async ({ browser }) => {
  const auditor = await signIn(browser, "read.only.auditor");
  await expect(auditor.getByRole("link", { name: "Event delivery" })).toBeVisible();
  await auditor.goto("/delivery");
  await expect(auditor.getByRole("heading", { name: "FactoryTrack", exact: true })).toBeVisible();
  await expect(auditor.getByRole("button", { name: "Replay" })).toHaveCount(0);
  const warehouse = await signIn(browser, "warehouse.operator");
  await expect(warehouse.getByRole("link", { name: "Event delivery" })).toHaveCount(0);
});
