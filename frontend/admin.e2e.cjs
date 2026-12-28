const { chromium, expect } = require("@playwright/test");
const base = "http://localhost:15150/api/v1";
async function run() {
  const browser = await chromium.launch({ channel: "msedge" });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(10000);
    p.on("response", (r) => {
      if (r.status() >= 400) console.log(r.url(), r.status());
    });
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("dialog", (d) => d.accept());
    await p.route("http://localhost:5000/**", (r) =>
      r.continue({ url: r.request().url().replace(":5000", ":15150") }),
    );
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).first().click();
    const fill = (name, value) =>
      p.getByLabel(name, { exact: true }).fill(value);
    const link = (name) => p.getByRole("link", { name, exact: true }).click();
    async function login(n) {
      await p.goto("http://localhost:5173/admin/login");
      await fill("Email", n + "@example.com");
      await fill("Password", process.env.ADMINLAB_PASSWORD);
      await click("Sign in");
      await p.getByRole("heading", { name: "Overview" }).waitFor();
    }
    await login("root");
    await link("Venues");
    await click("+ Add venue");
    await fill("Venue name", "Garden Theatre");
    await fill("City", "Delhi");
    await fill("Address", "Park Road");
    await click("Save changes");
    await p.getByText("Garden Theatre", { exact: true }).first().waitFor();
    await link("Administrators");
    await click("+ Assign administrator");
    await fill("Verified account email", "staff@example.com");
    await p.getByRole("checkbox").first().check();
    await click("Save changes");
    await p.getByText("staff@example.com").waitFor();
    await click("Sign out");
    await login("staff");
    await link("Events");
    await click("+ Add event");
    await p.getByLabel("Venue", { exact: true }).selectOption({ index: 1 });
    await fill("Event title", "Live music");
    await fill("Category", "Concert");
    await fill("Language", "Hindi");
    await click("Save changes");
    await p.locator("tbody").getByText("Live music", { exact: true }).waitFor();
    await link("Screens");
    await click("+ Add screen");
    await p.getByLabel("Venue", { exact: true }).selectOption({ index: 1 });
    await fill("Screen name", "Hall One");
    await click("Save changes");
    await p.getByText("Hall One", { exact: true }).waitFor();
    await click("Edit");
    await click("Gold");
    await click("Apply to row B");
    await click("Accessible");
    await p.getByRole("button", { name: /^B1 · Gold/ }).click();
    await click("Block / unblock");
    await p.getByRole("button", { name: /^C3 · Standard/ }).click();
    await click("Aisle after");
    await click("Aisle after column 5");
    await click("Save changes");
    await p.locator(".plan").waitFor({ state: "hidden" });
    await link("Shows");
    await click("+ Add show");
    for (const label of ["Venue", "Screen", "Event"])
      await p.getByLabel(label, { exact: true }).selectOption({ index: 1 });
    await p
      .getByLabel(/^Starts/)
      .fill(
        new Date(
          Date.now() +
            (330 + 45) * 60000 /* Delhi local time, 45 minutes to entry */,
        )
          .toISOString()
          .slice(0, 16),
      );
    await p.getByLabel(/^Gold ·/).fill("375.50");
    await click("Publish show");
    await p
      .locator("tbody")
      .getByText("SCHEDULED", { exact: false })
      .first()
      .waitFor();
    await p.setViewportSize({ width: 390, height: 844 });
    await click("Toggle navigation");
    await link("Overview");
    await p
      .locator("tbody")
      .getByText("Live music", { exact: true })
      .first()
      .waitFor();
    expect(
      await p.locator("body").evaluate((el) => el.scrollWidth),
    ).toBeLessThanOrEqual(390);
    const api = p.request;
    const loginResponse = await api.post(base + "/auth/login", {
      data: {
        email: "buyer@example.com",
        password: process.env.ADMINLAB_PASSWORD,
      },
    });
    const headers = {
      Authorization: "Bearer " + (await loginResponse.json()).access_token,
      "Idempotency-Key": "lab",
    };
    const show = (await (await api.get(base + "/events/1/shows")).json())
      .items[0];
    const seats = (
      await (await api.get(base + "/shows/" + show.id + "/seats")).json()
    ).items;
    expect(seats).toHaveLength(40);
    expect(seats.filter((s) => s.aisle_after)).toHaveLength(4);
    expect(seats[10]).toMatchObject({
      price: "375.50",
      category: "GOLD",
      accessible: true,
    });
    expect(seats[22].status).toBe("BLOCKED");
    async function post(url, data) {
      const res = await api.post(base + url, { data, headers });
      expect(res.ok()).toBeTruthy();
      return res.json();
    }
    const h = await post("/shows/" + show.id + "/holds", {
      show_seat_ids: [seats[0].show_seat_id],
    });
    const b = await post("/bookings", { hold_id: h.hold_id });
    const pay = await post("/payments", { booking_id: b.booking_id });
    expect(pay.provider).toBe("SIMULATED");
    await post("/payments/" + pay.payment_id + "/simulate", {
      outcome: "SUCCESS",
    });
    await expect
      .poll(
        async () =>
          (
            await (
              await api.get(base + "/bookings/" + b.booking_id, { headers })
            ).json()
          ).status,
        { timeout: 30000 },
      )
      .toBe("CONFIRMED");
    const staff = {
      Authorization:
        "Bearer " +
        (await p.evaluate(() => localStorage.getItem("access_token"))),
    };
    const dashboard = await api.get(base + "/admin/dashboard", {
      headers: staff,
    });
    const summary = await dashboard.json();
    expect(summary.metrics.tickets).toBe(1);
    expect(Number(summary.metrics.gross)).toBe(250);
    expect(summary.metrics.occupancy).toBe(2.6);
    for (const section of ["bookings", "payments", "refunds", "audit-logs"]) {
      const r = await api.get(base + "/admin/" + section, { headers: staff });
      expect(r.status()).toBe(200);
      if (section === "bookings")
        expect((await r.json()).items[0].customer).toBe("b***@example.com");
    }
    expect(
      (
        await api.post(base + "/admin/shows/" + show.id + "/cancel", {
          headers: staff,
          data: {},
        })
      ).status(),
    ).toBe(409);
    expect(errors).toEqual([]);
    console.log(
      "Admin assignment, publishing, mobile dashboard and customer checkout passed",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
