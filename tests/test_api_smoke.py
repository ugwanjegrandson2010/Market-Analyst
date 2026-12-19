"""Smoke tests for the Market-Analyst FastAPI app.

The app falls back to synthetic candles when a provider is unavailable, so
these tests keep the network out entirely by patching the market/harvest
engines. They also guard the router against duplicate paths, which FastAPI
silently shadows.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "market-ai" / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

import app.services.api.market as market  # noqa: E402
from main import app  # noqa: E402


def make_rows(count=120, start=100.0):
    rows = []
    for i in range(count):
        price = start + i * 0.5
        rows.append(
            {
                "timestamp": f"2026-01-{i % 28 + 1:02d}T00:00:00Z",
                "open": round(price - 0.5, 2),
                "high": round(price + 1.0, 2),
                "low": round(price - 1.0, 2),
                "close": round(price, 2),
                "volume": 1000 + i,
            }
        )
    return rows


class ApiSmokeTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.history_patch = mock.patch.object(
            market.engine,
            "get_history",
            side_effect=lambda symbol, timeframe="1h", limit=100: make_rows()[:limit],
        )
        self.history_patch.start()
        self.harvest_patch = mock.patch.object(
            market.harvester,
            "harvest",
            side_effect=lambda symbol: {
                "symbol": symbol,
                "quote": {"price": 42.0, "changePercent": 1.5},
                "headlines": ["test headline"],
                "token_counts": {"test": 1},
                "sources": [],
            },
        )
        self.harvest_patch.start()
        self.harvest_many_patch = mock.patch.object(
            market.harvester,
            "harvest_many",
            side_effect=lambda symbols: [{"symbol": s, "price": 1.0} for s in symbols],
        )
        self.harvest_many_patch.start()

    def tearDown(self):
        self.history_patch.stop()
        self.harvest_patch.stop()
        self.harvest_many_patch.stop()

    def test_analyze_route_is_registered_once(self):
        matches = [
            route
            for route in app.routes
            if getattr(route, "path", "") == "/api/analyze/{symbol}"
        ]
        self.assertEqual(len(matches), 1)

    def test_market_history_returns_ohlc(self):
        response = self.client.get("/api/market/BTC-USD")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsInstance(data, list)
        self.assertEqual(len(data), 100)
        self.assertEqual(
            set(data[0]),
            {"timestamp", "open", "high", "low", "close", "volume"},
        )

    def test_analyze_returns_indicators(self):
        response = self.client.get("/api/analyze/BTC-USD")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["symbol"], "BTC-USD")
        self.assertIn("latest", data)
        self.assertIn("indicators", data)

    def test_risk_analyze_returns_position(self):
        response = self.client.get("/api/risk/analyze/BTC-USD")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["symbol"], "BTC-USD")
        self.assertIn("entry_price", data)
        self.assertIn("stop_loss", data)

    def test_harvest_symbol(self):
        response = self.client.get("/api/harvest/BTC-USD")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["symbol"], "BTC-USD")
        self.assertEqual(data["quote"]["price"], 42.0)

    def test_harvest_all(self):
        response = self.client.get("/api/harvest/all")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("universe_size", data)
        self.assertIsInstance(data["results"], list)
        self.assertGreater(len(data["results"]), 0)


if __name__ == "__main__":
    unittest.main()
