import { api } from "./api";

declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => { open: () => void };
  }
}

const loadRazorpay = () =>
  new Promise<void>((resolve, reject) => {
    if (window.Razorpay) {
      resolve();
      return;
    }
    const script = document.createElement("script");
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.onload = () => resolve();
    script.onerror = () =>
      reject(new Error("Could not load Razorpay Checkout."));
    document.body.appendChild(script);
  });

export async function payBooking(bookingId: string) {
  const payment = await api<{
    payment_id: string;
    status: string;
    provider: string;
    provider_order_id?: string;
    razorpay_key_id?: string;
    amount: string;
    currency: string;
  }>("/payments", {
    method: "POST",
    headers: { "Idempotency-Key": `payment-${bookingId}` },
    body: JSON.stringify({ booking_id: bookingId }),
  });
  if (payment.status === "FAILED" || payment.status.startsWith("REFUND"))
    throw new Error("Check My bookings for the latest payment status.");
  if (payment.status === "INITIATED" && payment.provider === "RAZORPAY") {
    if (!payment.provider_order_id || !payment.razorpay_key_id)
      throw new Error("Checkout is unavailable. Check My bookings.");
    await loadRazorpay();
    await new Promise<void>((resolve, reject) => {
      if (!window.Razorpay) {
        reject(new Error("Razorpay Checkout is unavailable."));
        return;
      }
      const checkoutWindow = new window.Razorpay({
        key: payment.razorpay_key_id,
        amount: Math.round(Number(payment.amount) * 100),
        currency: payment.currency,
        name: "Tonight",
        description: "Ticket booking",
        order_id: payment.provider_order_id,
        handler: async (response: Record<string, string>) => {
          try {
            await api(`/payments/${payment.payment_id}/verify`, {
              method: "POST",
              body: JSON.stringify(response),
            });
            resolve();
          } catch (error) {
            reject(error);
          }
        },
        modal: {
          ondismiss: () =>
            reject(
              new Error(
                "Payment window was closed. Your seats remain held until the timer expires.",
              ),
            ),
        },
      });
      checkoutWindow.open();
    });
  } else if (
    payment.status === "INITIATED" &&
    payment.provider === "SIMULATED"
  ) {
    await api(`/payments/${payment.payment_id}/simulate`, {
      method: "POST",
      body: JSON.stringify({ outcome: "SUCCESS" }),
    });
  }
}
