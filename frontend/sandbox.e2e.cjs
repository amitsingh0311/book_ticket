const { chromium, expect } = require("@playwright/test");
async function run() {
  const interactive = process.argv.includes("--interactive");
  if (!process.env.SANDBOX_PASSWORD)
    throw Error("Set SANDBOX_PASSWORD for the temporary test server");
  const browser = await chromium.launch({
    channel: "msedge",
    headless: !interactive,
  });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(7000);
    const base = "http://127.0.0.1:15156/api/v1";
    const login = await p.request.post(base + "/auth/login", {
      data: {
        email: "sandbox@example.com",
        password: process.env.SANDBOX_PASSWORD,
      },
    });
    expect(login.status()).toBe(200);
    const token = (await login.json()).access_token;
    const headers = {
      Authorization: "Bearer " + token,
      "Idempotency-Key": "test-hold",
    };
    const hold = await p.request.post(base + "/shows/1/holds", {
      headers,
      data: { show_seat_ids: [1] },
    });
    expect(hold.ok()).toBeTruthy();
    const id = (await hold.json()).hold_id;
    await p.route("http://localhost:5000/**", async (r) => {
      if (r.request().url().includes("/socket.io/")) return r.abort();
      const response = await r.fetch({
        url: r
          .request()
          .url()
          .replace("http://localhost:5000", "http://127.0.0.1:15156"),
      });
      if (r.request().url().endsWith("/payments")) {
        const body = await response.json();
        console.log(
          "Test order",
          response.status(),
          body.status || body.error?.code,
        );
        if (
          body.status === "INITIATED" &&
          !body.razorpay_key_id?.startsWith("rzp_test_")
        )
          return r.abort();
      }
      await r.fulfill({ response });
    });
    await p.addInitScript(
      ({ token, id }) => {
        if (location.hostname === "localhost") {
          localStorage.setItem("access_token", token);
          sessionStorage.setItem("activeHold", id);
        }
      },
      { token, id },
    );
    await p.goto("http://localhost:5173/events/1");
    await p.getByRole("button", { name: "Pay and confirm" }).click();
    await p
      .locator("iframe.razorpay-checkout-frame")
      .waitFor({ state: "visible", timeout: 20000 });
    console.log("Razorpay Test Checkout opened for INR 10.");
    if (interactive) {
      console.log(
        "Complete the hosted test payment. Use only Razorpay test details.",
      );
      await p.locator(".receipt").waitFor({ timeout: 240000 });
      const result = await p.request.get(base + "/bookings", { headers });
      const booking = (await result.json()).items[0];
      expect(booking.status).toBe("CONFIRMED");
      expect(booking.items[0].ticket_code).toBeTruthy();
      console.log("Verified test capture and ticket issuance");
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e.message.slice(0, 400));
  process.exitCode = 1;
});
