import { chromium } from "@playwright/test";
const out = process.argv[2];
const b = await chromium.launch();
const p = await (await b.newContext({ viewport: { width: 1360, height: 900 } })).newPage();
await p.goto("http://localhost:3010/login");
await p.getByLabel("Email").fill("merchandiser@demo.example");
await p.getByLabel("Password").fill(process.env.DEMO_PASSWORD);
await p.getByRole("button", { name: "Sign in" }).click();
await p.getByText("Orders shipped per month").waitFor();
await p.screenshot({ path: `${out}/overview.png`, fullPage: true });
for (const [n, u] of [["order", "/orders/1990"], ["inventory", "/inventory?view=short"], ["counts", "/inventory?view=counts"]]) {
  await p.goto(`http://localhost:3010${u}`); await p.getByRole("table").first().waitFor(); await p.screenshot({ path: `${out}/${n}.png` });
}
const f = process.argv[3];
await p.goto("http://localhost:3010/documents");
await p.locator("input[type=file]").setInputFiles(f);
await p.getByText("Order details").or(p.getByText("Open the existing document")).first().waitFor();
if (await p.getByText("Open the existing document").count()) { await p.getByText("Open the existing document").click(); await p.getByText("Order details").waitFor(); }
await p.waitForTimeout(500);
await p.screenshot({ path: `${out}/review.png` });
await p.setViewportSize({ width: 390, height: 844 }); await p.goto("http://localhost:3010/"); await p.getByText("Orders shipped per month").waitFor(); await p.screenshot({ path: `${out}/phone.png` });
await b.close();
