import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.services.benchmark import _measure_http
from app.services.benchmark import benchmark_artifacts


class _HealthyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_args):
        pass


class BenchmarkTest(unittest.TestCase):
    def test_aws_estimate_includes_one_quarter(self):
        metrics = benchmark_artifacts(Path("."), {"region": "ap-south-1", "ok": False, "applied": True})
        self.assertGreater(metrics["estimated_monthly_cost_usd"], 0)
        self.assertEqual(metrics["estimated_quarterly_cost_usd"], round(metrics["estimated_monthly_cost_usd"] * 3, 2))

    def test_live_http_measurement_populates_dashboard_metrics(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _HealthyHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            metrics = _measure_http(f"http://127.0.0.1:{server.server_port}/", "test", requests=5)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(metrics["benchmark_requests"], 5)
        self.assertEqual(metrics["http_req_failed_rate"], 0)
        self.assertGreater(metrics["http_req_duration_avg_ms"], 0)
        self.assertGreaterEqual(metrics["http_req_duration_p95_ms"], metrics["http_req_duration_avg_ms"] * 0.5)
        self.assertGreater(metrics["http_reqs_per_second"], 0)


if __name__ == "__main__":
    unittest.main()
