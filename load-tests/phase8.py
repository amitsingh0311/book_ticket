"""Fault injection confined to the disposable phase8lab project."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import subprocess
import sys
import time
from uuid import uuid4


def docker(*args, code=None):
    return subprocess.run(["docker", *args], input=code, text=True, check=True,
                          capture_output=True, timeout=90).stdout.strip()


PROJECT = "phase8lab"


def name(service):
    return f"{PROJECT}-{service}-1"


def sql(query):
    return docker("exec", name("postgres"), "psql", "-Atq", "-v", "ON_ERROR_STOP=1",
                  "-U", "ticket_app", "-d", "ticket_booking", "-c", query)


def py(code):
    return docker("exec", "-i", name("api"), "python", "-", code=code)


def wait(predicate, seconds=100):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(1)
    raise TimeoutError("Recovery deadline exceeded")


@contextmanager
def offline(service):
    docker("stop", "-t", "3", name(service))
    try:
        yield
    finally:
        docker("start", name(service))


def post(i, path, body, expected=(201,)):
    raw = py(f"""
import json, requests
data=json.load(open('/tmp/phase7.json'))
r=requests.post('http://localhost:5000/api/v1/{path}', json={body!r}, timeout=25,
    headers={{'Authorization':'Bearer '+data['tokens'][{i}], 'Idempotency-Key':'p8-{i}-{path}'}})
print(json.dumps([r.status_code,r.json()]))
""")
    status, result = json.loads(raw)
    assert status in expected, (status, result)
    return result


def hold(i, expected=(201,)):
    return post(i, "shows/1/holds", {"show_seat_ids": [i]}, expected)


def order(i):
    h = hold(i)["hold_id"]
    b = post(i, "bookings", {"hold_id": h})["booking_id"]
    p = post(i, "payments", {"booking_id": b})
    assert p["provider"] == "SIMULATED"
    return b, p["payment_id"]


def pay(i, pid, outcome="SUCCESS"):
    return post(i, f"payments/{pid}/simulate", {"outcome": outcome}, (202, 200))


def confirmed(b):
    return sql(f"select status from bookings where id='{b}'") == "CONFIRMED"


def kafka(i):
    b, p = order(i)
    with offline("kafka"):
        pay(i, p)
        time.sleep(6)
        assert not confirmed(b)
        assert sql(f"select status from outbox_events where aggregate_id='{p}'") == "PENDING"
    wait(lambda: confirmed(b))
    assert pay(i, p).get("duplicate")
    wait(lambda: sql(f"select count(*) from notification_service.deliveries where booking_id='{b}' and status='SENT'") == "1")
    print("Kafka recovered pending payment and ignored repeat success")


def redis(i):
    with offline("redis"):
        h = hold(i)
        assert h["status"] == "ACTIVE"
        assert sql(f"select status from show_seats where id={i}") == "HELD"
    assert hold(i)["hold_id"] == h["hold_id"]
    print("Redis outage retained reservation and retry identity")


def expiry(i):
    with offline("celery-worker"):
        h = hold(i)["hold_id"]
        sql(f"update seat_holds set expires_at=now()-interval '1 second' where id='{h}'")
        time.sleep(32)
        assert sql(f"select status from show_seats where id={i}") == "HELD"
    wait(lambda: sql(f"select status from show_seats where id={i}") == "AVAILABLE")
    print("Worker recovered and released expired inventory")


def database(i):
    # Block the last write in the hold transaction so the restart interrupts it.
    docker("exec", "-d", name("postgres"), "psql", "-U", "ticket_app", "-d", "ticket_booking",
           "-c", "begin; lock idempotency_records in share mode; select pg_sleep(45); rollback")
    wait(lambda: sql("select count(*) from pg_locks where relation='idempotency_records'::regclass and mode='ShareLock'") == "1")
    with ThreadPoolExecutor(1) as pool:
        interrupted = pool.submit(hold, i, (503,))
        wait(lambda: sql("select count(*) from pg_locks where relation='idempotency_records'::regclass and not granted") == "1", 4)
        docker("restart", "-t", "2", name("postgres"))
        interrupted.result()
    wait(lambda: docker("inspect","-f","{{.State.Health.Status}}",name("postgres")) == "healthy")
    assert sql(f"select status from show_seats where id={i}") == "AVAILABLE"
    assert hold(i)["hold_id"] == hold(i)["hold_id"]
    print("PostgreSQL rolled back partial hold and retry succeeded once")


def refund(i):
    b, p = order(i)
    sql(f"update seat_holds set expires_at=now()-interval '1 second' where id=(select hold_id from bookings where id='{b}')")
    pay(i, p)
    wait(lambda: sql(f"select status from payments where id='{p}'") == "REFUNDED")
    assert sql(f"select status from bookings where id='{b}'") == "EXPIRED"
    assert pay(i, p).get("duplicate")
    assert sql(f"select count(*) from outbox_events where aggregate_id='{p}' and event_type='PAYMENT_REFUND_REQUIRED'") == "1"
    print("Late payment completed one simulated refund")


def crash(i):
    b, p = order(i)
    with offline("booking-consumer"):
        # Run the real consumer with a test-only process exit at its first ack.
        code = f"""
import os, booking_consumer as c
original = c.handle_payment_event
def exit_after_commit(app, event):
    original(app, event)
    if event['payload']['payment_id'] == '{p}':
        open('/tmp/crash-{i}', 'w').write(event['event_id'])
        os._exit(71)
c.handle_payment_event = exit_after_commit
c.main()
"""
        docker("exec", "-d", name("api"), "python", "-c", code)
        pay(i, p)
        wait(lambda: py(f"import os;print(os.path.isfile('/tmp/crash-{i}'))") == "True")
        assert confirmed(b)
    wait(lambda: py("""
from kafka import KafkaConsumer, TopicPartition
from booking_consumer import CONSUMER_NAME
c=KafkaConsumer(bootstrap_servers='kafka:29092',group_id=CONSUMER_NAME,enable_auto_commit=False)
tp=TopicPartition('payment.events.v1',0)
print(c.committed(tp)==c.end_offsets([tp])[tp])
c.close()
""") == "True")
    wait(lambda: sql(f"select count(*) from notification_service.deliveries where booking_id='{b}' and status='SENT'") == "1")
    assert sql(f"select count(*) from booking_audit_logs where booking_id='{b}' and action='CONFIRMED'") == "1"
    assert sql(f"select count(*) from outbox_events where aggregate_id='{b}' and event_type='BOOKING_CONFIRMED'") == "1"
    print("Consumer restarted, caught up and retained exactly one confirmation")


def replay(i):
    b, p = order(i)
    with offline("celery-worker"):
        pay(i, p)
        success, stale = str(uuid4()), str(uuid4())
        py(f"""
from kafka import KafkaProducer
import json
producer=KafkaProducer(bootstrap_servers='kafka:29092')
for event_id,outcome in [('{stale}','FAILED'),('{success}','SUCCESS'),('{success}','SUCCESS')]:
    event=dict(event_id=event_id,event_type='PAYMENT_'+outcome,
               payload=dict(payment_id='{p}',booking_id='{b}',outcome=outcome))
    producer.send('payment.events.v1',key=b'{p}',value=json.dumps(event).encode()).get(timeout=10)
producer.close()
""")
        wait(lambda: sql(f"select count(*) from consumed_domain_events where event_id in ('{success}','{stale}')") == "2")
    wait(lambda: sql(f"select count(*) from consumed_domain_events where event_id in (select id from outbox_events where aggregate_id='{p}' and event_type='PAYMENT_SUCCEEDED')") == "1")
    assert confirmed(b), sql(f"select status from bookings where id='{b}'")
    assert sql(f"select count(*) from outbox_events where aggregate_id='{p}' and event_type='PAYMENT_REFUND_REQUIRED'") == "0"
    print("Stale failure, duplicate success and original outbox delivery confirmed once")


if __name__ == "__main__":
    if not __debug__ or not sys.argv[1:]:
        raise SystemExit("Use normal Python with scenario:seat arguments")
    for service in ("api","postgres","booking-consumer","redis","kafka","celery-worker"):
        assert docker("inspect", "-f", '{{index .Config.Labels "com.docker.compose.project"}}', name(service)) == "phase8lab"
    assert py("import json; print(json.load(open('/tmp/phase7.json'))['seats'][:100]==list(range(1,101)))") == "True"
    for test in sys.argv[1:]:
        scenario, i = test.split(":")
        print("Testing", scenario, flush=True)
        cases = {fn.__name__: fn for fn in (kafka, redis, expiry, database, crash, replay, refund)}
        cases[scenario](int(i))
