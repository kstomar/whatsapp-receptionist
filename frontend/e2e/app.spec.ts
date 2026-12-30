import { expect, type Page, test } from "@playwright/test";

const PAGES = ["/", "/conversations", "/takeover", "/customers", "/leads", "/appointments", "/analytics", "/knowledge", "/templates", "/simulator", "/integrations", "/usage",
  "/settings", "/settings?tab=services", "/settings?tab=hours", "/settings?tab=staff", "/settings?tab=booking", "/settings?tab=assistant", "/settings?tab=account"];

for (const [name, width] of [["desktop", 1360], ["phone", 390]] as const) {
  test(`every page works on ${name}`, async ({ page }) => {
    const problems: string[] = [];
    page.on("console", (message) => message.type() === "error" && problems.push(`${page.url()}: ${message.text()}`));
    page.on("pageerror", (error) => problems.push(`${page.url()}: ${error.message}`));
    await page.setViewportSize({ width, height: 850 });
    for (const path of PAGES) {
      await page.goto(path);
      await expect(page.locator("h1").first()).toBeVisible();
      await expect(page.getByText("Loading…")).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${path} scrolls sideways`).toBeLessThanOrEqual(0);
      if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}${path.replace(/\W+/g, "-")}.png` });
    }
    expect(problems).toEqual([]);
  });
}

async function openChat(page: Page) {
  const phone = `91${Date.now()}`.slice(0, 13);
  await page.goto("/simulator");
  await page.getByLabel("Number").fill(phone);
  const chat = page.getByRole("region", { name: "Simulated phone" });
  const say = async (text: string, answer: RegExp) => {
    await chat.getByRole("textbox", { name: "Message" }).fill(text);
    await chat.getByRole("button", { name: "Send", exact: true }).click();
    await expect(chat.getByText(answer).last()).toBeVisible({ timeout: 15_000 });
  };
  return { phone, chat, say };
}

test("a customer asks, books and gets a reminder", async ({ page }) => {
  const { phone, chat, say } = await openChat(page);
  await say("haircut ka price kitna hai?", /₹500/);
  await say("do you have parking for my car?", /basement/);
  await say("I want to book a haircut", /Available times/);
  await chat.getByRole("button", { name: /AM|PM/ }).last().click();
  await expect(chat.getByText(/What name/)).toBeVisible({ timeout: 15_000 });
  await say("Rahul Sharma", /Please confirm/);
  await chat.getByRole("button", { name: "Yes, confirm" }).click();
  await expect(chat.getByText(/appointment is confirmed/)).toBeVisible({ timeout: 15_000 });
  await chat.getByRole("button", { name: "Yes", exact: true }).click();
  await expect(chat.getByText(/remind you/)).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Send reminders now" }).click();
  await expect(chat.getByText(/Reminder: your Haircut/).first()).toBeVisible({ timeout: 15_000 });
  await page.goto("/customers");
  await page.getByLabel("Search").fill(phone);
  await page.getByRole("link", { name: "Rahul Sharma" }).click();
  await expect(page.getByText(/Agreed on/)).toBeVisible();
});

test("staff take over, reply and hand back", async ({ page }) => {
  const { phone, say } = await openChat(page);
  await say("I want to talk to a human", /team/);
  await page.goto("/takeover");
  await page.getByLabel("Search").fill(phone);
  await page.getByRole("region", { name: "Conversation list" }).getByRole("button").first().click();
  await page.getByLabel("Reply").fill("Hello, this is Neha.");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Hello, this is Neha." }).getByText("Sent")).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Hand back to AI" }).click();
  await expect(page.getByRole("button", { name: "Take over" })).toBeVisible();
});
