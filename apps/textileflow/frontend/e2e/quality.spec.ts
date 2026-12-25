import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { signIn } from "./helpers";

// One worker runs these in order: one test switches the model version that the others score with.
test.describe.configure({ mode: "default" });

// Real inspections: the VisionQC service runs the fitted PatchCore model on the generated fabric images.
const FABRIC = join(process.cwd(), "../../../datasets/synthetic/fabric");
const labels = readFileSync(join(FABRIC, "ground_truth/fabric_labels.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
const hole = labels.find((l) => l.split === "test" && l.defect === "hole" && l.texture === "plain").image;
const holes = labels.filter((l) => l.split === "test" && l.defect === "hole" && l.texture === "plain").map((l) => l.image);
const good = labels.find((l) => l.split === "test" && l.defect === null && l.texture === "plain").image;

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

test("a reviewer asks for the item to be inspected again; the new image is linked and the first stays as it was", async ({ browser }) => {
  const inspector = await signIn(browser, "quality.inspector");
  await inspector.goto("/quality");
  await inspector.locator("input[type=file]").setInputFiles(join(FABRIC, holes[1]));
  await inspector.getByLabel("Batch or roll").fill("E2E-ROLL-2");
  await inspector.getByRole("button", { name: "Inspect" }).click();
  await expect(inspector.getByRole("heading", { name: /Inspection \d+/ })).toBeVisible();
  const first = inspector.url();
  const firstId = first.split("/").pop();

  const owner = await signIn(browser, "factory.owner");
  await owner.goto(first);
  await owner.getByLabel("Inspect again first").check();
  await owner.getByLabel("Reason").fill("Edge is folded, look again after flattening");
  await owner.getByRole("button", { name: "Record decision" }).click();
  await expect(owner.locator("p").filter({ hasText: "Edge is folded, look again after flattening" })).toContainText("Inspect again by");

  // The form carries the link and the batch; the person only picks the new image.
  await expect(owner.getByRole("heading", { name: "Inspect the item again" })).toBeVisible();
  await expect(owner.getByLabel("Batch or roll")).toHaveCount(0);
  await owner.locator("input[type=file]").setInputFiles(join(FABRIC, good));
  await owner.getByRole("button", { name: "Inspect again" }).click();
  await expect(owner).not.toHaveURL(first);
  await expect(owner.getByText(`Inspects again the item of inspection ${firstId}`)).toBeVisible();
  await expect(owner.getByText("batch E2E-ROLL-2", { exact: false })).toBeVisible();
  const second = owner.url().split("/").pop();

  await owner.getByRole("link", { name: `inspection ${firstId}` }).click();
  const again = owner.getByRole("region", { name: "Inspected again" }).or(owner.locator("section", { hasText: "Inspected again" }));
  await expect(again.getByRole("link", { name: second! })).toBeVisible();
  // The original decision is untouched.
  await expect(owner.getByText("Edge is folded, look again after flattening")).toBeVisible();
  await owner.screenshot({ path: "test-results/quality-reinspection.png", fullPage: true });

  await owner.goto("/quality?review=");
  await expect(owner.getByRole("row").filter({ has: owner.getByRole("link", { name: second!, exact: true }) })).toContainText(`again, of ${firstId}`);
});

test("station health follows the replay client's heartbeat", async ({ browser }) => {
  const page = await signIn(browser, "quality.inspector");
  await page.goto("/quality");
  const row = page.getByRole("row").filter({ hasText: "Fabric inspection 2" }).filter({ hasText: "Replay" });
  await expect(row).toContainText("Never seen");
  const r = await page.request.post("/vqc/api/v1/stations/FAB-IN-2/heartbeat", { data: { source: "REPLAY" }, headers: { "X-Requested-With": "textileflow" } });
  expect(r.status()).toBe(200);
  await page.reload();
  await expect(row).toContainText("Online");
});

test("only an administrator switches the model version, with a reason, and can switch back", async ({ browser }) => {
  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/quality/model");
  await expect(owner.getByRole("heading", { name: "Fitted versions" })).toBeVisible();
  await expect(owner.getByText("Only an administrator can switch the version in use.")).toBeVisible();
  await expect(owner.getByRole("button", { name: "Use this version" })).toHaveCount(0);

  const admin = await signIn(browser, "administrator");
  await admin.goto("/quality/model");
  const inUse = admin.getByRole("row").filter({ hasText: "In use" });
  await expect(inUse).toHaveCount(1);
  const before = (await inUse.locator("code").innerText()).trim();
  const other = admin.getByRole("row").filter({ has: admin.getByRole("button", { name: "Use this version" }) }).first();
  const target = (await other.locator("code").innerText()).trim();
  await other.getByRole("button", { name: "Use this version" }).click();
  const dialog = admin.getByRole("dialog");
  await dialog.getByLabel("Reason").fill("E2E: roll back to the earlier fit");
  await dialog.getByRole("button", { name: "Switch version" }).click();
  await expect(dialog).toBeHidden();
  await expect(admin.getByRole("row").filter({ hasText: "In use" }).locator("code")).toHaveText(target);
  await expect(admin.getByRole("heading", { name: target })).toBeVisible();
  await admin.screenshot({ path: "test-results/quality-model-versions.png", fullPage: true });

  // Switch back, so the other tests score with the version they started with.
  await admin.getByRole("row").filter({ hasText: before }).getByRole("button", { name: "Use this version" }).click();
  await dialog.getByLabel("Reason").fill("E2E: back to the version in use before");
  await dialog.getByRole("button", { name: "Switch version" }).click();
  await expect(admin.getByRole("row").filter({ hasText: "In use" }).locator("code")).toHaveText(before);
});
