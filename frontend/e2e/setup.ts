import { expect, test } from "@playwright/test";

/** Sign in once and make sure the business has a service, using a test database. */
test("sign in and configure", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/login/);
  await page.getByLabel("Email").fill(process.env.E2E_EMAIL ?? "owner@example.com");
  await page.getByLabel("Password").fill("wrong-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Wrong email" })).toBeVisible();
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD ?? "owner-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();

  await page.goto("/settings");
  await page.getByLabel("Business name").fill("Glow Studio");
  await page.getByLabel("Address").fill("12 MG Road, Indore");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved")).toBeVisible();

  await page.goto("/settings?tab=services");
  await expect(page.getByText("No services yet").or(page.getByRole("table"))).toBeVisible();
  if (!(await page.getByRole("cell", { name: "Haircut" }).count())) {
    await page.getByRole("button", { name: "Add service" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Name", { exact: true }).fill("Haircut");
    await dialog.getByLabel("Price", { exact: true }).fill("500");
    await dialog.getByLabel("Approve this price").check();
    await dialog.getByRole("button", { name: "Save" }).click();
  }
  await expect(page.getByText("₹500")).toBeVisible();

  await page.goto("/knowledge");
  await page.getByRole("tab", { name: "FAQs" }).click();
  await expect(page.getByText("No questions yet").or(page.getByRole("listitem").first())).toBeVisible();
  if (!(await page.getByText("Is parking available?").count())) {
    await page.getByRole("button", { name: "Add question" }).click();
    await page.getByRole("dialog").getByLabel("Question").fill("Is parking available?");
    await page.getByRole("dialog").getByRole("textbox", { name: "Answer" }).fill("Yes, there is free parking in the basement.");
    await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
    await expect(page.getByText("free parking in the basement")).toBeVisible();
  }
  await page.context().storageState({ path: "test-results/.session.json" });
});
