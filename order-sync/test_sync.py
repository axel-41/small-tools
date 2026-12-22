import http.server
import json
import threading
import unittest
from pathlib import Path

import sync

ORDERS = json.loads(Path(__file__).with_name("orders.json").read_text(encoding="utf-8"))


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.db, self.sent, self.alerts, self.waits = sync.open_db(":memory:"), [], [], []
        self.addCleanup(self.db.close)

    def run_sync(self, send=None, orders=ORDERS):
        return sync.sync(self.db, orders, send or (lambda p: self.sent.append(p) or "S1"), self.alerts.append, wait=self.waits.append)

    def test_each_order_once(self):
        self.assertEqual((self.run_sync(orders=ORDERS + ORDERS), self.run_sync()), (1, 0))
        self.assertEqual([p["external_id"] for p in self.sent], ["1001"])

    def test_bad_order_is_reported_once_and_does_not_stop_the_rest(self):
        self.run_sync(orders=ORDERS[::-1])
        self.run_sync()
        self.assertEqual(self.alerts, ["Order 1003 is blocked: shipping address without address1"])
        self.assertEqual(len(self.sent), 1)

    def test_outage_then_recovery(self):
        def down(payload):
            raise sync.Unavailable("supplier answered 503")
        self.assertEqual(self.run_sync(down), 0)
        self.assertEqual(self.waits, [1, 2])
        self.assertEqual(self.run_sync(), 1)

    def test_refusal_is_not_retried(self):
        calls = []
        def refuse(payload):
            calls.append(1)
            raise sync.Refused("supplier answered 422")
        self.run_sync(refuse)
        self.run_sync(refuse)
        self.assertEqual(len(calls), 1)

    def test_real_http(self):
        seen, answers = [], [(503, {}), (200, {"id": 77}), (400, {"error": "bad file"})]

        class Supplier(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                seen.append(self.headers["Idempotency-Key"])
                code, body = answers.pop(0)
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Supplier)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        send = sync.http_send(f"http://127.0.0.1:{server.server_port}", "test")
        self.assertEqual(self.run_sync(send), 1)
        self.assertEqual(seen, ["1001", "1001"])
        self.assertEqual(self.run_sync(send, [ORDERS[0] | {"id": 1004}]), 0)
        self.assertIn("Order 1004 is blocked: supplier answered 400", self.alerts[-1])


if __name__ == "__main__":
    unittest.main()
