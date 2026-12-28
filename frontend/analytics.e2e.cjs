// Run after the adminlab publishing fixture. All API calls target the isolated stack.
const { chromium, expect } = require("@playwright/test");
const fs = require("node:fs/promises");
async function run() {
  if (!process.env.ADMINLAB_PASSWORD)
    throw Error("Set ADMINLAB_PASSWORD first");
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    const p = await browser.newPage({ viewport: { width: 1366, height: 940 } });
    p.setDefaultTimeout(15000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    await p.route("http://localhost:5000/**", (r) =>
      r.continue({ url: r.request().url().replace(":5000", ":15150") }),
    );
    await p.goto("http://localhost:5173/admin/login");
    await p.getByLabel("Email", { exact: true }).fill("staff@example.com");
    await p
      .getByLabel("Password", { exact: true })
      .fill(process.env.ADMINLAB_PASSWORD);
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).first().click();
    await click("Sign in");
    await p.getByRole("link", { name: "Analytics" }).click();
    const fit = async () =>
      expect(
        await p.locator("body").evaluate((el) => el.scrollWidth),
      ).toBeLessThanOrEqual(p.viewportSize().width);
    await p
      .getByLabel(/Through/)
      .fill(new Date(Date.now() + 2 * 86400000).toISOString().slice(0, 10));
    await p.getByLabel("Payment mode").selectOption("SIMULATED");
    await p.getByLabel("Group sales").selectOption("week");
    await p.locator(".insights .tiles").first().waitFor();
    await fit();
    const capture = async (name) => {
      if (process.env.ANALYTICS_PREVIEW)
        await p.screenshot({
          path: process.env.ANALYTICS_PREVIEW + "/" + name + ".png",
        });
    };
    await p.waitForTimeout(600);
    await capture("sales");
    await click("Seat tiers");
    await p.getByText("STANDARD", { exact: true }).first().waitFor();
    await click("Theatres");
    await p.locator(".heat span").first().waitFor();
    expect(await p.locator(".heat span").count()).toBe(39);
    const cost = p.getByText("Add cost", { exact: true });
    if (await cost.count()) {
      await click("Add cost");
      await p.getByLabel("Show cost in INR").fill("120.50");
      await click("Save");
      await p
        .getByText(/120.5.*Edit/)
        .first()
        .waitFor();
    }
    await p.setViewportSize({ width: 390, height: 930 });
    await fit();
    await p.getByRole("columnheader", { name: "Utilization" }).waitFor();
    await capture("theatres");
    for (const format of ["CSV", "Excel", "PDF"]) {
      await p.getByLabel("Export format").selectOption(format);
      const pending = p.waitForEvent("download", { timeout: 30000 });
      await click("Export report");
      const download = await pending;
      const bytes = await fs.readFile(await download.path());
      if (format === "CSV") {
        expect(bytes.toString()).toContain("Garden Theatre");
        expect(bytes.toString()).toContain("120.5");
        expect(bytes.toString()).not.toContain("example.com");
      } else
        expect(bytes.subarray(0, format === "Excel" ? 2 : 4).toString()).toBe(
          format === "Excel" ? "PK" : "%PDF",
        );
      if (process.env.ANALYTICS_PREVIEW)
        await download.saveAs(
          process.env.ANALYTICS_PREVIEW +
            "/" +
            format +
            "." +
            download.suggestedFilename().split(".").pop(),
        );
      console.log(format, bytes.length);
    }
    await click("Sales");
    await p.getByLabel("Payment mode").selectOption("LIVE");
    await p.getByText("No paid bookings for this selection.").waitFor();
    await fit();
    expect(errors).toEqual([]);
    console.log(
      "Analytics, mode filters, costs, occupancy, mobile and downloads passed",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
