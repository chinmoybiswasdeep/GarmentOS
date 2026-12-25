import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

// Runs only with `make e2e-ai`: the API in FULL_AI mode and the local model from `make llm`. Nothing here is mocked.
test.skip(!process.env.E2E_FULL_AI, "needs the local model: run `make llm`, then `make e2e-ai`");
test.setTimeout(240_000);

test("a cited handbook answer, and a refusal when the handbook has no answer", async ({ browser }) => {
  const page = await signIn(browser, "finance.officer");
  await page.goto("/handbook");
  await page.getByLabel("Question").fill("Within how many days must standard suppliers be paid?");
  await page.getByRole("button", { name: "Ask" }).click();
  const answer = page.locator("section").filter({ has: page.getByRole("heading", { name: "Answer" }) });
  await expect(answer).toContainText("60 days", { timeout: 60_000 });
  await expect(answer.getByRole("link", { name: "[fin-7] Payment terms" })).toBeVisible();

  await page.getByLabel("Question").fill("What is the canteen menu on Friday?");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(answer.getByText("Not in the handbook")).toBeVisible({ timeout: 60_000 });
});

test("finance drafts a dispute with the model; the owner approves it and the invoice is disputed", async ({ browser }) => {
  const finance = await signIn(browser, "finance.officer");
  await finance.goto("/finance");
  await finance.getByRole("button", { name: "Run matching" }).click();
  await expect(finance.getByText("Invoices checked")).toBeVisible();
  await finance.getByLabel("Issue").selectOption("PRICE_ABOVE_ORDER");
  const row = finance.locator("tbody tr").first();
  const invoice = (await row.getByRole("button").innerText()).trim();
  await row.getByRole("button").click();

  const dialog = finance.getByRole("dialog");
  await dialog.getByRole("button", { name: "Draft dispute with AI" }).click();
  // The model may fail the checks; that is a real outcome, and the trace must say why.
  const done = dialog.getByRole("link", { name: /Read the draft|See what happened/ });
  await expect(done).toBeVisible({ timeout: 150_000 });
  test.skip((await done.innerText()).startsWith("See what happened"), "the draft did not pass the checks this time; see the run trace");
  await done.click();
  await expect(finance.getByText("Waiting for someone with finance rights")).toBeVisible();
  await expect(finance.getByRole("button", { name: "Approve and record dispute" })).toHaveCount(0);
  const run = finance.url();

  const owner = await signIn(browser, "factory.owner");
  await owner.goto(run);
  await expect(owner.getByText("Letter to the supplier (not sent)")).toBeVisible();
  await expect(owner.getByText(invoice).first()).toBeVisible();
  await owner.getByLabel("Reason").fill("Price is above the purchase order; dispute it");
  await owner.getByRole("button", { name: "Approve and record dispute" }).click();
  await expect(owner.getByText("Price is above the purchase order; dispute it")).toBeVisible();

  await owner.goto(`/finance?q=${invoice}&review=DISPUTED`);
  await expect(owner.getByRole("row").filter({ hasText: invoice }).first()).toContainText("Disputed");
});

test("the copilot answers from tool results with the model, and declines what the records cannot answer", async ({ browser }, info) => {
  const owner = await signIn(browser, "factory.owner");
  await owner.goto("/copilot");
  await owner.getByLabel("Question").fill("How short are we of MAT-001?");
  await owner.getByRole("button", { name: "Ask" }).click();
  const turn = owner.locator("section").filter({ hasText: "How short are we of MAT-001?" }).first();
  await expect(turn.getByRole("link", { name: "Trace" }).first()).toBeVisible({ timeout: 60_000 });
  await expect(turn.getByText("T1 Material position")).toBeVisible();
  await expect(turn.getByText(/Written by the local model .* every number was found in them/)).toBeVisible();
  await expect(turn).toContainText("[T1]");
  await owner.screenshot({ path: info.outputPath("copilot-answer.png"), fullPage: true });

  await owner.getByLabel("Question").fill("What will the weather be in Dhaka tomorrow?");
  await owner.getByRole("button", { name: "Ask" }).click();
  const none = owner.locator("section").filter({ hasText: "What will the weather be in Dhaka tomorrow?" }).first();
  await expect(none.getByText("The tools found nothing that answers this.")).toBeVisible({ timeout: 60_000 });
});
