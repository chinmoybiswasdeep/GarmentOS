import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { signIn } from "./helpers";

// Real inspections: the VisionQC service runs the fitted PatchCore model on the generated fabric images.
const FABRIC = join(process.cwd(), "../../../datasets/synthetic/fabric");
const labels = readFileSync(join(FABRIC, "ground_truth/fabric_labels.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
const hole = labels.find((l) => l.split === "test" && l.defect === "hole" && l.texture === "plain").image;

test("an inspector uploads a defective image; someone else confirms the rejection", async ({ browser }) => {
  const inspector = await signIn(browser, "quality.inspector");
  await inspector.getByRole("link", { name: "Fabric inspection" }).click();
  await inspector.locator("input[type=file]").setInputFiles(join(FABRIC, hole));
  await inspector.getByLabel("Batch or roll").fill("E2E-ROLL-1");
  await inspector.getByRole("button", { name: "Inspect" }).click();
  await expect(inspector.getByRole("heading", { name: /Inspection \d+/ })).toBeVisible();
  await expect(inspector.getByText("Reject proposed")).toBeVisible();
  await expect(inspector.getByRole("img", { name: /Inspected image/ })).toBeVisible();
  // The person who submitted the image may neither confirm nor overturn the proposed rejection.
  await expect(inspector.getByText(/someone else must decide/)).toBeVisible();
  await expect(inspector.getByRole("button", { name: "Record decision" })).toHaveCount(0);
  const url = inspector.url();

  const owner = await signIn(browser, "factory.owner");
  await owner.goto(url);
  await owner.getByLabel("Reject").check();
  await owner.getByLabel("Reason").fill("Hole through the fabric, confirmed");
  await owner.getByRole("button", { name: "Record decision" }).click();
  await expect(owner.getByText("Hole through the fabric, confirmed")).toBeVisible();
  await expect(owner.getByText("The model had proposed rejection.")).toBeVisible();

  await owner.goto("/quality?review=DONE");
  await expect(owner.getByRole("row").filter({ hasText: "E2E-ROLL-1" })).toContainText("Rejected");
});

test("a blank capture is refused without a score", async ({ browser }) => {
  const page = await signIn(browser, "quality.inspector");
  await page.goto("/quality");
  // A flat grey image has no texture to inspect.
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAQAAAAEACAAAAAB5Gfe6AAAB9UlEQVR4AeXBAQEAAACCIH3u9IYExjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvxjfjm/HN+GZ8M74Z34xvA5DLgQGkEMjIAAAAAElFTkSuQmCC", "base64");
  await page.locator("input[type=file]").setInputFiles({ name: "grey.png", mimeType: "image/png", buffer: png });
  await page.getByRole("button", { name: "Inspect" }).click();
  await expect(page.getByRole("heading", { name: /Inspection \d+/ })).toBeVisible();
  await expect(page.getByText("Unusable image", { exact: true })).toBeVisible();
  await expect(page.getByText("No visible texture (blank or covered lens)")).toBeVisible();
});

test("roles without quality rights do not see inspection", async ({ browser }) => {
  const page = await signIn(browser, "finance.officer");
  await expect(page.getByRole("link", { name: "Fabric inspection" })).toHaveCount(0);
  const merch = await signIn(browser, "merchandiser");
  await merch.goto("/quality");
  await expect(merch.getByRole("heading", { name: "Fabric inspection" })).toBeVisible();
  await expect(merch.getByRole("button", { name: "Inspect" })).toHaveCount(0);
});
