"""Независимая приёмка PM сервиса заказов (E07): выполняется внутри пода orders-api.

Шаги: здоровье, миграция, создание заказа и идемпотентность ключа, событие в потоке ORDERS, обработка,
идемпотентность повторной доставки, сбой первой доставки и повтор, кэш ORDERS_CACHE (наполнение,
инвалидация, попадание). Каждый критерий печатается строкой `CRIT <имя> <PASS|FAIL> <деталь>`;
итог — `PM_ACCEPT <N>/<M>`.
"""
import asyncio
import json
import os
import time
import urllib.error
import urllib.request
import uuid

import asyncpg
import nats

BASE = "http://127.0.0.1:8000"
SUBJECT = "orders.created"
STREAM = "ORDERS"
DURABLE = "orders-handler"
BUCKET = "ORDERS_CACHE"

results = []


def crit(name, ok, detail):
    results.append(bool(ok))
    print(f"CRIT {name} {'PASS' if ok else 'FAIL'} {detail}", flush=True)


def call(method, path, payload=None, headers=None):
    data = json.dumps(payload).encode() if payload is not None else None
    head = {"Content-Type": "application/json"}
    head.update(headers or {})
    request = urllib.request.Request(BASE + path, data=data, headers=head, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as error:
        body = error.read().decode()
        try:
            return error.code, json.loads(body or "{}")
        except ValueError:
            return error.code, {"raw": body}


def event_for(order_id, event_id, customer, amount="10.00", currency="RUB"):
    return {"schema_version": 1, "event": SUBJECT, "event_id": str(event_id), "order_id": str(order_id),
            "customer": customer, "amount": amount, "currency": currency,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())}


async def wait_processed(con, order_id, timeout=45.0):
    deadline = time.monotonic() + timeout
    row = None
    while time.monotonic() < deadline:
        row = await con.fetchrow("SELECT status, processed_at FROM orders WHERE id = $1", order_id)
        if row and row["status"] == "processed":
            return row
        await asyncio.sleep(0.5)
    return row


async def kv_state(kv, order_id):
    try:
        entry = await kv.get(f"order.{order_id}")
    except Exception as error:  # noqa: BLE001 — отсутствие ключа и есть результат
        return "missing", f"{type(error).__name__}"
    if entry.value is None:
        return "missing", "delete marker"
    payload = json.loads(entry.value)
    return "present", payload.get("status")


async def main():
    status, _ = call("GET", "/healthz")
    ready, _ = call("GET", "/readyz")
    crit("health", status == 200 and ready == 200, f"healthz={status} readyz={ready}")

    con = await asyncpg.connect(host="postgres", port=5432, user="zephyr",
                                password=os.environ.get("PGPASSWORD", ""), database="orders")
    tables = [row["table_name"] for row in await con.fetch(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY 1")]
    crit("migration", {"orders", "processed_events"} <= set(tables), f"tables={tables}")

    # создание заказа и идемпотентность ключа запроса
    key = f"pm-accept-{uuid.uuid4()}"
    body = {"customer": "PM-accept", "amount": "12.34", "currency": "RUB"}
    s1, b1 = call("POST", "/orders", body, {"Idempotency-Key": key})
    s2, b2 = call("POST", "/orders", body, {"Idempotency-Key": key})
    order_id = b1.get("id")
    count = await con.fetchval("SELECT count(*) FROM orders WHERE client_key = $1", key)
    crit("create", s1 == 201 and bool(order_id) and s2 == 201 and b2.get("id") == order_id and count == 1,
         f"status={s1}/{s2} id={order_id} same_id={b2.get('id') == order_id} rows_for_key={count}")
    if not order_id:
        print(f"PM_ACCEPT {sum(results)}/{len(results)}", flush=True)
        return
    oid = uuid.UUID(order_id)

    # событие и обработка
    row = await wait_processed(con, oid, timeout=20.0)
    event_id = uuid.uuid5(uuid.NAMESPACE_URL, f"orders.created:{order_id}")
    processed = await con.fetchval("SELECT count(*) FROM processed_events WHERE event_id = $1 AND order_id = $2", event_id, oid)
    crit("processing", row is not None and row["status"] == "processed" and row["processed_at"] is not None and processed == 1,
         f"status={row['status'] if row else None} processed_at_set={bool(row and row['processed_at'])} processed_events={processed}")

    nc = await nats.connect("nats://nats:4222")
    js = nc.jetstream()
    info = await js.stream_info(STREAM)
    consumer = await js.consumer_info(STREAM, DURABLE)
    crit("stream", info.config.name == STREAM and "orders.>" in list(info.config.subjects) and info.state.messages >= 1,
         f"stream={info.config.name} subjects={list(info.config.subjects)} messages={info.state.messages} "
         f"consumer={consumer.name} delivered={consumer.delivered.consumer_seq} ack_floor={consumer.ack_floor.consumer_seq} "
         f"pending={consumer.num_pending}")

    # идемпотентность повторной доставки: тот же event_id, новый Nats-Msg-Id
    before = await con.fetchval("SELECT count(*) FROM processed_events")
    stamp_before = await con.fetchval("SELECT processed_at FROM orders WHERE id = $1", oid)
    await js.publish(SUBJECT, json.dumps(event_for(oid, event_id, "PM-accept", "12.34")).encode(),
                     headers={"Nats-Msg-Id": str(uuid.uuid4()), "Content-Type": "application/json"})
    await asyncio.sleep(4)
    after = await con.fetchval("SELECT count(*) FROM processed_events")
    stamp_after = await con.fetchval("SELECT processed_at FROM orders WHERE id = $1", oid)
    status_after = await con.fetchval("SELECT status FROM orders WHERE id = $1", oid)
    crit("redelivery_idempotent", before == after and stamp_before == stamp_after and status_after == "processed",
         f"processed_events {before}->{after} processed_at_unchanged={stamp_before == stamp_after} status={status_after}")

    # сбой первой доставки и повтор: событие для заказа, которого ещё нет в БД
    ghost = uuid.uuid4()
    ghost_event = uuid.uuid4()
    redelivered_before = (await js.consumer_info(STREAM, DURABLE)).num_redelivered
    await js.publish(SUBJECT, json.dumps(event_for(ghost, ghost_event, "PM-ghost")).encode(),
                     headers={"Nats-Msg-Id": str(ghost_event), "Content-Type": "application/json"})
    await asyncio.sleep(3)
    redelivered_mid = (await js.consumer_info(STREAM, DURABLE)).num_redelivered
    await con.execute(
        "INSERT INTO orders (id, customer, amount, currency, status, published) VALUES ($1, $2, 10.00, 'RUB', 'new', true)",
        ghost, "PM-ghost")
    row = await wait_processed(con, ghost, timeout=45.0)
    ghost_processed = await con.fetchval("SELECT count(*) FROM processed_events WHERE event_id = $1", ghost_event)
    crit("first_delivery_failure_retry",
         redelivered_mid > redelivered_before and row is not None and row["status"] == "processed" and ghost_processed == 1,
         f"num_redelivered {redelivered_before}->{redelivered_mid} status={row['status'] if row else None} processed_events={ghost_processed}")

    # кэш: наполнение, инвалидация обработчиком, попадание
    kv = await js.key_value(BUCKET)
    cached = uuid.uuid4()
    cached_event = uuid.uuid5(uuid.NAMESPACE_URL, f"orders.created:{cached}")
    await con.execute(
        "INSERT INTO orders (id, customer, amount, currency, status, published) VALUES ($1, $2, 5.00, 'RUB', 'new', true)",
        cached, "PM-cache")
    code, payload = call("GET", f"/orders/{cached}")
    state, value = await kv_state(kv, cached)
    crit("cache_fill", code == 200 and payload.get("status") == "new" and state == "present" and value == "new",
         f"get={code} status={payload.get('status')} kv={state}:{value}")
    await js.publish(SUBJECT, json.dumps(event_for(cached, cached_event, "PM-cache", "5.00")).encode(),
                     headers={"Nats-Msg-Id": str(cached_event), "Content-Type": "application/json"})
    row = await wait_processed(con, cached, timeout=20.0)
    state, value = await kv_state(kv, cached)
    crit("cache_invalidation", row is not None and row["status"] == "processed" and state == "missing",
         f"status={row['status'] if row else None} kv_after_processing={state}:{value}")
    code, payload = call("GET", f"/orders/{cached}")
    state, value = await kv_state(kv, cached)
    await con.execute("UPDATE orders SET customer = 'PM-cache-db' WHERE id = $1", cached)
    code2, payload2 = call("GET", f"/orders/{cached}")
    crit("cache_hit", code == 200 and payload.get("status") == "processed" and state == "present" and value == "processed"
         and code2 == 200 and payload2.get("customer") == "PM-cache",
         f"get={code}/{code2} status={payload.get('status')} kv={state}:{value} customer_after_db_update={payload2.get('customer')}")

    print(f"ORDERS_TOTAL orders={await con.fetchval('SELECT count(*) FROM orders')} "
          f"processed_events={await con.fetchval('SELECT count(*) FROM processed_events')}", flush=True)
    await con.close()
    await nc.close()
    print(f"PM_ACCEPT {sum(results)}/{len(results)}", flush=True)


asyncio.run(main())
