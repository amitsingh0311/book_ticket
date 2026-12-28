// Run immediately after admin.e2e.cjs on the disposable simulated-payment stack.
const { chromium, expect } = require("@playwright/test");
async function run() {
  const password = process.env.ADMINLAB_PASSWORD;
  if (!password) throw Error("Set ADMINLAB_PASSWORD for the adminlab fixture");
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(10000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    await p.route("http://localhost:5000/**", (r) =>
      r.continue({ url: r.request().url().replace(":5000", ":15150") }),
    );
    const promo = "SAVE" + Date.now();
    await p.goto("http://localhost:5173/admin/login");
    await p.getByLabel("Email", { exact: true }).fill("staff@example.com");
    await p.getByLabel("Password", { exact: true }).fill(password);
    await p.getByRole("button", { name: "Sign in" }).click();
    await p.getByRole("link", { name: "Promotions" }).click();
    await p.getByRole("button", { name: "New promotion" }).click();
    await p.getByLabel("Offer venue").selectOption({ index: 1 });
    await p.getByLabel("Promo code").fill(promo);
    await p.getByLabel("Discount value").fill("10");
    await p
      .getByLabel("Expires (local time)")
      .fill(new Date(Date.now() + 2 * 86400000).toISOString().slice(0, 16));
    await p.getByLabel("Show in customer offers").check();
    await p.getByRole("button", { name: "Publish promotion" }).click();
    await p.getByText(promo, { exact: false }).waitFor();
    await p.setViewportSize({ width: 390, height: 844 });
    expect(
      await p.locator("body").evaluate((el) => el.scrollWidth),
    ).toBeLessThanOrEqual(390);
    await p.setViewportSize({ width: 1366, height: 900 });
    await p.getByRole("button", { name: "Sign out" }).click();
    await p.waitForURL("**/admin/login");
    await p.goto("http://localhost:5173/");
    await p.locator(".event-card").first().click();
    await p.locator(".feature").waitFor();
    expect(p.url()).toContain("/events/1");
    await p.reload();
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).first().click();
    const fit = async () =>
      expect(
        await p.locator("body").evaluate((el) => el.scrollWidth),
      ).toBeLessThanOrEqual(p.viewportSize().width);
    await p.locator(".feature").waitFor();
    await fit();
    await p.setViewportSize({ width: 390, height: 844 });
    await fit();
    await click("Choose seats");
    await p.locator(".seat.available").first().click();
    await fit();
    await p.getByRole("link", { name: "Sign in to reserve" }).click();
    await p.getByLabel("Email address").fill("buyer@example.com");
    await p.getByLabel("Password", { exact: true }).fill(password);
    await p.locator(".primary-auth").click();
    await click("Reserve and review");
    await p.locator(".review").waitFor();
    await fit();
    await p.reload();
    await p.locator(".review").waitFor();
    await click("Release seats and choose again");
    await p.locator(".seat.available").first().click();
    await click("Highlight accessible seats");
    await click("Zoom out");
    await click("Zoom in");
    expect(
      await p.getByRole("button", { name: /^B1 · Gold · Accessible/ }).count(),
    ).toBe(1);
    await p.locator('.seat.available[data-tier="GOLD"]').first().click();
    expect(await p.locator(".seat.blocked").first().isDisabled()).toBeTruthy();
    expect(await p.locator(".checkout-card").innerText()).toContain("625.50");
    await fit();
    await click("Reserve and review");
    await p.locator(".review").waitFor();
    await p.getByLabel("Promo code").fill(promo);
    await click("Apply");
    await p
      .getByText(/562[.]95/)
      .first()
      .waitFor();
    await fit();
    await p.route(
      "**/payments/*/simulate",
      (r) =>
        r.fulfill({
          status: 503,
          json: { error: { message: "Interrupted checkout" } },
        }),
      { times: 1 },
    );
    await click("Pay and confirm");
    await p
      .getByText("Interrupted checkout", { exact: false })
      .first()
      .waitFor();
    await p.getByRole("link", { name: "My bookings", exact: true }).click();
    await p.getByRole("button", { name: /^Pending/ }).click();
    await click("Resume checkout");
    await p
      .getByText(/562[.]95/)
      .first()
      .waitFor();
    await p.getByText(/total is locked/).waitFor();
    await click("Pay and confirm");
    await p.locator(".receipt").waitFor({ timeout: 30000 });
    expect(await p.locator(".receipt").innerText()).toContain(
      "Booking confirmed",
    );
    await fit();
    const passUrl = await p.locator(".receipt a").getAttribute("href");
    await p.goto("http://localhost:5173/events/1");
    await click("Save event");
    await p.getByRole("button", { name: "Saved", exact: true }).waitFor();
    await p.getByRole("link", { name: /For you/ }).click();
    await p.getByText("Starting soon").first().waitFor();
    await fit();
    const calendarFile = p.waitForEvent("download");
    await p.getByText("Add to calendar").first().click();
    expect((await calendarFile).suggestedFilename()).toContain(".ics");
    await click("Mark all as read");
    await p.getByText("Mark all as read").waitFor({ state: "hidden" });
    await click("Preferences");
    await p.getByLabel(/Offer alerts/).check();
    await expect(p.getByLabel(/Offer alerts/)).toBeEnabled();
    await expect(p.getByLabel(/Offer alerts/)).toBeChecked();
    await p.reload();
    await p.getByText("Venue offer").first().waitFor();
    await p
      .getByRole("button", { name: /^Saved/ })
      .first()
      .click();
    await p.locator(".my-grid h3").first().waitFor();
    await fit();
    await p
      .getByRole("button", { name: /^Offers/ })
      .first()
      .click();
    await p.getByText(promo, { exact: false }).first().waitFor();
    await fit();
    await p.getByRole("button", { name: /^Inbox/ }).click();
    await p
      .locator('a[href="' + passUrl + '"]')
      .first()
      .click();
    await p.locator(".pass canvas").first().waitFor();
    expect(await p.locator(".pass canvas").count()).toBe(2);
    await fit();
    const image = await p
      .locator(".pass canvas")
      .first()
      .evaluate((el) => el.toDataURL());
    const code = await p.locator(".pass code").first().innerText();
    const download = p.waitForEvent("download", { timeout: 30000 });
    await click("Download PDF");
    const file = await download;
    expect(file.suggestedFilename()).toMatch(/\.pdf$/);
    expect(
      (await require("node:fs/promises").readFile(await file.path()))
        .subarray(0, 4)
        .toString(),
    ).toBe("%PDF");
    await p.addInitScript((src) => {
      navigator.mediaDevices.getUserMedia = async () => {
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 500;
        const ctx = canvas.getContext("2d");
        const img = new Image();
        img.src = src;
        await img.decode();
        ctx.drawImage(img, 0, 0, 500, 500);
        const stream = canvas.captureStream(10);
        const t = setInterval(() => ctx.drawImage(img, 0, 0, 500, 500), 100);
        stream.oninactive = () => clearInterval(t);
        return stream;
      };
    }, image);
    await p.goto("http://localhost:5173/admin/login");
    await p.getByLabel("Email", { exact: true }).fill("staff@example.com");
    await p.getByLabel("Password", { exact: true }).fill(password);
    await click("Sign in");
    await click("Toggle navigation");
    await p.getByRole("link", { name: "Finance" }).click();
    await p.getByText("Simulated payments", { exact: true }).waitFor();
    await fit();
    await click("Toggle navigation");
    await p.getByRole("link", { name: "Check-in" }).click();
    await p.getByLabel("Show", { exact: true }).selectOption({ index: 1 });
    await click("Scan and admit");
    await p.getByText(/Admitted · Seat/).waitFor();
    await fit();
    await p.getByLabel("Ticket code").fill(code);
    await click("Verify and admit");
    await p.getByText(/Already checked in/).waitFor();
    expect(errors).toEqual([]);
    console.log(
      "Event deep link, mobile seats, sign-in, hold recovery, checkout, PDF, camera admission and duplicate rejection passed",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
