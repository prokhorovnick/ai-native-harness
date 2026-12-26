"""Повторная проверка критерия «сбой первой доставки и повтор» с правильным моментом замера."""
import asyncio, json, os, time, uuid
import asyncpg, nats

STREAM, DURABLE, SUBJECT = "ORDERS", "orders-handler", "orders.created"


def event_for(order_id, event_id):
    return {"schema_version": 1, "event": SUBJECT, "event_id": str(event_id), "order_id": str(order_id),
            "customer": "PM-retry", "amount": "7.00", "currency": "RUB",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())}


async def main():
    con = await asyncpg.connect(host="postgres", port=5432, user="zephyr", password=os.environ.get("PGPASSWORD", ""), database="orders")
    nc = await nats.connect("nats://nats:4222")
    js = nc.jetstream()
    ghost, ghost_event = uuid.uuid4(), uuid.uuid4()
    before = (await js.consumer_info(STREAM, DURABLE)).num_redelivered
    await js.publish(SUBJECT, json.dumps(event_for(ghost, ghost_event)).encode(),
                     headers={"Nats-Msg-Id": str(ghost_event), "Content-Type": "application/json"})
    await asyncio.sleep(1.5)
    early = (await js.consumer_info(STREAM, DURABLE)).num_redelivered
    first = await con.fetchval("SELECT count(*) FROM processed_events WHERE event_id = $1", ghost_event)
    await asyncio.sleep(5.5)
    late = (await js.consumer_info(STREAM, DURABLE)).num_redelivered
    still = await con.fetchval("SELECT count(*) FROM processed_events WHERE event_id = $1", ghost_event)
    await con.execute("INSERT INTO orders (id, customer, amount, currency, status, published) VALUES ($1, 'PM-retry', 7.00, 'RUB', 'new', true)", ghost)
    deadline = time.monotonic() + 60
    row = None
    while time.monotonic() < deadline:
        row = await con.fetchrow("SELECT status, processed_at FROM orders WHERE id = $1", ghost)
        if row and row["status"] == "processed":
            break
        await asyncio.sleep(0.5)
    done = await con.fetchval("SELECT count(*) FROM processed_events WHERE event_id = $1", ghost_event)
    ok = early == before and first == 0 and late > before and still == 0 and row is not None and row["status"] == "processed" and done == 1
    print(f"CRIT first_delivery_failure_retry {'PASS' if ok else 'FAIL'} order={ghost} num_redelivered {before}->{early}->{late} "
          f"processed_events_before_insert={first}/{still} after={done} status={row['status'] if row else None}", flush=True)
    await con.close(); await nc.close()

asyncio.run(main())
