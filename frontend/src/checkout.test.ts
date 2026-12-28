import { expect, it, vi } from "vitest";
import { api } from "./api";
import { payBooking } from "./checkout";

vi.mock("./api", () => ({ api: vi.fn() }));
const request = vi.mocked(api);

it("reuses the request key and skips already successful payments", async () => {
  request.mockResolvedValue({ status: "SUCCESS", provider: "SIMULATED" });
  await payBooking("b1");
  await payBooking("b1");
  expect(request).toHaveBeenCalledTimes(2);
  expect(request.mock.calls[0]).toEqual(request.mock.calls[1]);
  expect(request.mock.calls[0][1]?.headers).toEqual({
    "Idempotency-Key": "payment-b1",
  });
});

it("simulates initiated test payments", async () => {
  request
    .mockReset()
    .mockResolvedValueOnce({
      status: "INITIATED",
      provider: "SIMULATED",
      payment_id: "p1",
    });
  await payBooking("b1");
  expect(request.mock.calls[1][0]).toBe("/payments/p1/simulate");
});

it("never opens another checkout while the provider is processing", async () => {
  request
    .mockReset()
    .mockResolvedValue({ status: "PROCESSING", provider: "RAZORPAY" });
  await payBooking("pending");
  expect(request).toHaveBeenCalledTimes(1);
});
it("stops checkout when the payment has entered the refund flow", async () => {
  request
    .mockReset()
    .mockResolvedValue({ status: "REFUND_REQUIRED", provider: "RAZORPAY" });
  await expect(payBooking("refunded")).rejects.toThrow(/My bookings/);
  expect(request).toHaveBeenCalledTimes(1);
});
