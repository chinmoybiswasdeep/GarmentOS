import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { signIn, truth, upload } from "./helpers";

// Every primary page, signed in as the factory owner (who may open all of them): automated accessibility
// checks (axe, WCAG 2.2 A and AA rules) and, with E2E_SHOTS set to a folder, the screenshot matrix of
// section 7.2. Automated checks find some problems; they do not show that a page conforms.

const PAGES: [string, string][] = [
  ["overview", "/"], ["orders", "/orders"], ["order", "/orders/FIRST"], ["documents", "/documents"], ["approvals", "/approvals"],
  ["inventory", "/inventory"], ["inventory-short", "/inventory?view=short"], ["procurement", "/procurement"], ["planning", "/planning"],
  ["suppliers", "/suppliers"], ["catalogue", "/catalogue"], ["finance", "/finance"], ["quality", "/quality"], ["quality-model", "/quality/model"],
  ["floor", "/floor"], ["transport", "/floor/transport"], ["simulation", "/floor/simulation"], ["handbook", "/handbook"], ["copilot", "/copilot"],
  ["ai-runs", "/ai"], ["audit", "/audit"], ["delivery", "/delivery"], ["reconciliation", "/reconciliation"], ["alerts", "/alerts"],
  ["health", "/health"], ["timeline", "/timeline?order=FIRST_NO"],
];
const WIDTHS = [375, 768, 1024, 1440, 1920];
const WIDE_SET = new Set(["overview", "orders", "order", "floor", "quality", "alerts", "health"]);
const SHOTS = process.env.E2E_SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const shot = async (page: Page, name: string, fullPage = true) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage }); };

/** Wait until the page has its heading and nothing is still loading. */
async function settled(page: Page) {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "Loading" })).toHaveCount(0, { timeout: 15_000 });
}

async function axe(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  return result.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.length, first: v.nodes[0]?.target.join(" ") }));
}

test("every primary page passes the automated accessibility rules, at desktop width", async ({ browser }) => {
  test.setTimeout(300_000);
  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/orders");
  await owner.getByRole("row").nth(1).getByRole("link").first().click();
  await expect(owner.getByRole("heading", { level: 1 })).toContainText(" for ");
  const orderUrl = new URL(owner.url()).pathname;
  const orderNo = (await owner.getByRole("heading", { level: 1 }).textContent())!.split(" ")[0];
  await owner.setViewportSize({ width: 1440, height: 900 });
  const found: Record<string, unknown> = {};
  for (const [name, path] of PAGES) {
    await owner.goto(path.replace("/orders/FIRST", orderUrl).replace("FIRST_NO", orderNo));
    await settled(owner);
    const violations = await axe(owner);
    if (violations.length) found[name] = violations;
    await shot(owner, `${name}-1440`);
  }
  if (SHOTS) writeFileSync(`${SHOTS}/axe.json`, JSON.stringify(found, null, 2));
  const serious = Object.entries(found).flatMap(([page, vs]) => (vs as any[]).filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${page}: ${v.id} (${v.nodes}) ${v.first}`));
  expect(serious, "serious or critical accessibility violations").toEqual([]);
});

test("the main pages work at phone, tablet and large widths, and reflow at 320 px", async ({ browser }) => {
  test.setTimeout(180_000);
  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/orders");
  await owner.getByRole("row").nth(1).getByRole("link").first().click();
  await expect(owner.getByRole("heading", { level: 1 })).toContainText(" for ");
  const orderUrl = new URL(owner.url()).pathname;
  for (const width of WIDTHS.filter((w) => w !== 1440)) {
    await owner.setViewportSize({ width, height: width < 800 ? 844 : 900 });
    for (const [name, path] of PAGES.filter(([n]) => WIDE_SET.has(n))) {
      await owner.goto(path.replace("/orders/FIRST", orderUrl));
      await settled(owner);
      await shot(owner, `${name}-${width}`, false);
    }
  }
  // 320 CSS px is 1280 px at 200 % zoom (WCAG 1.4.10): the page itself must not scroll sideways; wide tables
  // scroll inside their own panel.
  await owner.setViewportSize({ width: 320, height: 640 });
  for (const [name, path] of PAGES.filter(([n]) => WIDE_SET.has(n))) {
    await owner.goto(path.replace("/orders/FIRST", orderUrl));
    await settled(owner);
    const overflow = await owner.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `${name} scrolls sideways at 320 px`).toBeLessThanOrEqual(0);
  }
  await shot(owner, "orders-320-menu", false);
});

test("states: keyboard focus, an empty list, permission denied, and the menu on a phone", async ({ browser }) => {
  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/");
  await settled(owner);
  await owner.keyboard.press("Tab");
  await expect(owner.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await owner.keyboard.press("Tab");
  await expect(owner.getByRole("link", { name: /TextileFlow/ })).toBeFocused();
  await owner.keyboard.press("Tab");
  await shot(owner, "state-keyboard-focus", false);

  await owner.goto("/approvals");
  await owner.getByLabel("Status").selectOption("STALE");
  await expect(owner.getByText("No request has this status.").or(owner.getByRole("heading", { level: 3 })).first()).toBeVisible();
  await shot(owner, "state-empty", false);

  const warehouse = await signIn(browser, "warehouse.operator");
  await expect(warehouse.getByRole("link", { name: "Audit trail" })).toHaveCount(0);
  await warehouse.goto("/audit");
  await expect(warehouse.getByRole("alert")).toContainText("Ask an administrator");
  // Retrying cannot help, and the export would be refused too, so neither is offered.
  await expect(warehouse.getByRole("button", { name: "Try again" })).toHaveCount(0);
  await expect(warehouse.getByRole("link", { name: /Download/ })).toHaveCount(0);
  await shot(warehouse, "state-permission-denied", false);

  await warehouse.setViewportSize({ width: 375, height: 812 });
  await warehouse.goto("/");
  await warehouse.getByRole("button", { name: "Menu" }).click();
  await expect(warehouse.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Inventory" })).toBeVisible();
  await shot(warehouse, "state-phone-menu", false);
});

test("document review: a scanned purchase order beside the fields read from it", async ({ browser }) => {
  const merch = await signIn(browser, "merchandiser");
  const scan = truth.find((t) => t.doc_type === "PURCHASE_ORDER" && t.filename.endsWith("png"))!;
  await upload(merch, scan.filename);
  await settled(merch);
  const violations = (await axe(merch)).filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(violations, "serious or critical accessibility violations").toEqual([]);
  await merch.setViewportSize({ width: 1440, height: 900 });
  await shot(merch, "document-review", false);
});

test("the app is served with a content security policy, and a stored PDF may be framed by it alone", async ({ browser }) => {
  const merch = await signIn(browser, "merchandiser");
  const page = await merch.goto("/");
  const policy = page!.headers()["content-security-policy"];
  expect(policy).toContain("script-src 'self'");
  expect(policy).toContain("frame-ancestors 'none'");
  // The last PDF: the order-flow test uploads the first, and a second upload of a file is refused.
  const pdf = truth.filter((t) => t.doc_type === "PURCHASE_ORDER" && t.filename.endsWith("pdf")).at(-1)!;
  await upload(merch, pdf.filename);
  const id = new URL(merch.url()).pathname.split("/").pop();
  const file = await merch.request.get(`/api/v1/documents/${id}/file`);
  expect(file.headers()["x-frame-options"]).toBe("SAMEORIGIN");
  expect(file.headers()["content-security-policy"]).toBe("frame-ancestors 'self'");
  // The frame on the document page loads (a blocked frame never fires its load event with the PDF's URL).
  await expect(merch.locator("iframe")).toHaveAttribute("src", new RegExp(`/api/v1/documents/${id}/file`));
});
