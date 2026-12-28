"""Run on a freshly seeded phase9lab Compose project."""
import phase8 as lab


def exercise(i):
    lab.PROJECT = "phase9lab"
    if not __debug__ or lab.py("import os; print(os.getenv('APP_ENV'))") != "development":
        raise RuntimeError("Use the isolated development stack")
    assert lab.docker("exec", lab.name("payment-service"), "printenv", "PAYMENT_PROVIDER") == "SIMULATED"
    b, p = lab.order(i)
    lab.pay(i, p)
    lab.wait(lambda: lab.confirmed(b))
    result = lab.post(i, f"bookings/{b}/cancel", {}, (200,))
    assert result["refunds"][0]["status"] == "REFUND_REQUIRED", result
    lab.wait(lambda: lab.sql(f"select status from payments where id='{p}'") == "REFUNDED")
    assert lab.pay(i, p)["duplicate"]
    assert lab.sql(f"select status from show_seats where id={i}") == "AVAILABLE"
    print("Cancelled, released inventory, completed simulation and ignored duplicate success")
    lab.refund(i+1)
    lab.wait(lambda: lab.sql("select count(*) from notification_service.deliveries where event_type='REFUNDED' and status='SENT'") == "2")
    assert lab.sql("select count(distinct provider_refund_id) from payments where status='REFUNDED'") == "2"
    print("Two distinct refunds and two refund emails")


if __name__ == "__main__":
    exercise(1)
