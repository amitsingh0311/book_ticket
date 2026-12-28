/** Small, framework-independent rules used by the booking screen. */

export function remainingHoldSeconds(expiresAt: string, now = Date.now()): number {
  return Math.max(0, Math.ceil((new Date(expiresAt).getTime() - now) / 1000));
}

export function canSelectAnotherSeat(selectedCount: number, maximum = 10): boolean {
  return selectedCount < maximum;
}

export type Refund = {
  payment_id: string;
  status: string;
  currency: string;
  amount: string;
  reference: string | null;
  simulated: boolean;
};

export function refundPending(refund: Refund): boolean {
  return ["REFUND_REQUIRED", "REFUND_INITIATED", "REFUND_PROCESSING"].includes(refund.status);
}

export function refundLabel(status: string): string {
  switch (status) {
    case "REFUND_REQUIRED": return "Queued for refund";
    case "REFUND_INITIATED": return "Submitting refund";
    case "REFUND_PROCESSING": return "Waiting for provider confirmation";
    case "REFUNDED": return "Refund processed";
    case "REFUND_FAILED": return "Refund failed. Contact support with your booking reference.";
    default: return "Refund needs review. Contact support with your booking reference.";
  }
}
