"""Send each paid shop order to a print supplier once: python sync.py orders.json --dry-run

Every step is saved in SQLite, so a crash, a retry or the same order received twice never prints a book twice.
Python 3.10+, no dependency.
"""
import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request


class Refused(Exception):
    """The supplier read the order and said no: sending it again would not help."""


class Unavailable(Exception):
    """The supplier did not take the order: safe to try again."""


def open_db(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, state TEXT NOT NULL, detail TEXT NOT NULL, updated REAL NOT NULL)")
    return db


def to_supplier(order):
    """Shop order -> supplier order. Raises ValueError with a sentence a person can act on."""
    address = order.get("shipping_address") or {}
    missing = [k for k in ("name", "address1", "city", "zip", "country_code") if not address.get(k)]
    if missing:
        raise ValueError("shipping address without " + ", ".join(missing))
    items = [{"file": i.get("print_file"), "quantity": i.get("quantity")} for i in order.get("line_items") or []]
    if not items:
        raise ValueError("no item to print")
    for item in items:
        if not str(item["file"] or "").startswith("https://"):
            raise ValueError("an item has no print file")
        if type(item["quantity"]) is not int or item["quantity"] < 1:
            raise ValueError("an item has no valid quantity")
    return {"external_id": str(order["id"]), "ship_to": address, "items": items}


def http_send(url, key):
    def send(payload):
        # Idempotency-Key: if the answer gets lost, the supplier recognises the second try
        request = urllib.request.Request(url, json.dumps(payload).encode(), {
            "Content-Type": "application/json", "Authorization": f"Bearer {key}", "Idempotency-Key": payload["external_id"]})
        try:
            with urllib.request.urlopen(request, timeout=20) as answer:
                return str(json.load(answer)["id"])
        except urllib.error.HTTPError as e:
            if e.code in (408, 429) or e.code >= 500:
                raise Unavailable(f"supplier answered {e.code}") from e
            raise Refused(f"supplier answered {e.code}: {e.read(300).decode('utf-8', 'replace')}") from e
        except (OSError, ValueError, KeyError) as e:
            raise Unavailable(f"no clear answer ({type(e).__name__})") from e
    return send


def sync(db, orders, send, alert, tries=3, wait=time.sleep):
    """Return the number of orders sent now. States: sent, blocked (a person must act), waiting (tried again next run)."""
    sent = 0
    for order in orders:
        number = str(order.get("id") or "")
        if not number or order.get("financial_status") != "paid":
            continue
        row = db.execute("SELECT state FROM orders WHERE id=?", (number,)).fetchone()
        if row and row[0] in ("sent", "blocked"):
            continue
        state, detail = "waiting", ""
        try:
            payload = to_supplier(order)
            for attempt in range(tries):
                try:
                    state, detail = "sent", send(payload)
                    sent += 1
                    break
                except Unavailable as e:
                    state, detail = "waiting", str(e)
                    if attempt + 1 < tries:
                        wait(2 ** attempt)
        except (ValueError, Refused) as e:
            state, detail = "blocked", str(e)
        with db:
            db.execute("INSERT OR REPLACE INTO orders VALUES(?,?,?,?)", (number, state, detail, time.time()))
        if state != "sent":
            alert(f"Order {number} is {state}: {detail}")
    return sent


def main():
    parser = argparse.ArgumentParser(description="Send paid orders to the print supplier, once each.")
    parser.add_argument("orders", help="JSON file: a list of orders")
    parser.add_argument("--db", default="orders.db")
    parser.add_argument("--dry-run", action="store_true", help="show what would be sent, send and save nothing")
    args = parser.parse_args()
    with open(args.orders, encoding="utf-8") as f:
        orders = json.load(f)
    if args.dry_run:
        db, send = open_db(":memory:"), lambda payload: print(json.dumps(payload, indent=2)) or "dry-run"
    else:
        try:
            db, send = open_db(args.db), http_send(os.environ["SUPPLIER_URL"], os.environ["SUPPLIER_KEY"])
        except KeyError as e:
            sys.exit(f"Set {e.args[0]} first, or use --dry-run.")
    count = sync(db, orders, send, alert=lambda message: print("ALERT", message, file=sys.stderr))
    print(f"{count} order(s) {'would be ' if args.dry_run else ''}sent.")


if __name__ == "__main__":
    main()
