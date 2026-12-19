import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from praecursor.collectors.fake_market_data_source import FakeMarketDataSource
from praecursor.data.data_manager import DataManager
from praecursor.notifications.telegram import TelegramReportFormatter
from praecursor.storage.price_cache import PriceCache
from praecursor.workflows.scanner import ScannerWorkflow


class TelegramFormatterTests(unittest.TestCase):
    @staticmethod
    def saved_rows(count=5, *, long=False, context=True):
        rows = []
        for rank in range(1, count + 1):
            reasons = [("Price < EMA20 & liquid " + "x" * 3000) if long else "Price > EMA20",
                       "Liquidity confirmed"]
            if context:
                reasons.append(("Repeat from <2026-11-05>" if rank % 2 else "New versus <2026-11-05>"))
            rows.append(dict(
                candidate_rank=rank, symbol=f"TEST{rank}", next_day_score=70,
                latest_close=100, next_day_target=105, next_day_stop_loss=97,
                selection_reasons=reasons,
                source_status=("Single source — latest candle not independently confirmed"
                               if rank % 2 else "Corroborated by 2 sources"),
                next_day_probability=None,
            ))
        return dict(signals=rows, target_session="2026-11-06", price_session="2026-11-05")

    def test_snapshot_renders_repeat_context_separately_and_keeps_source_caution(self):
        message = TelegramReportFormatter().format_snapshot(self.saved_rows())
        self.assertIn("\nRepeat from &lt;2026-11-05&gt;\n", message)
        self.assertIn("\nNew versus &lt;2026-11-05&gt;\n", message)
        self.assertIn("Single source — latest candle not independently confirmed", message)
        self.assertIn("Corroborated by 2 sources", message)
        self.assertNotIn("stale", message.lower())

    def test_snapshot_long_items_stay_under_telegram_limit_and_preserve_context(self):
        saved = self.saved_rows(long=True)
        for row in saved["signals"]:
            row["selection_reasons"] += ["<long>" * 100] * 4
            row["plans"] = {"next_day": dict(status="heuristic-active", policy="structure-atr-v2",
                gross_reward_risk=1.5, net_reward_risk=1.4, scenario_cost_bps=25)}
            row["next_day_probability"] = .51
        saved["paper"] = dict(session=saved["target_session"], orders=[
            dict(symbol=r["symbol"], decision="watch_only", reasons=["<reason>" * 200])
            for r in saved["signals"]])
        message = TelegramReportFormatter().format_snapshot(saved)
        self.assertLessEqual(len(message), 3500)
        self.assertEqual(message.count("Watch only"), 5)
        self.assertEqual(message.count("Close / target / stop"), 5)
        self.assertEqual(message.count("Validated target-touch"), 5)
        for rank in range(1, 6):
            self.assertIn(f"#{rank} TEST{rank}", message)
        self.assertEqual(message.count("Repeat from &lt;2026-11-05&gt;"), 3)
        self.assertEqual(message.count("New versus &lt;2026-11-05&gt;"), 2)

    def test_snapshot_without_prior_context_and_with_shortage_is_explicit(self):
        saved = self.saved_rows(count=4, context=False)
        message = TelegramReportFormatter().format_snapshot(saved)
        self.assertIn("Only 4/5 candidates passed", message)
        self.assertNotIn("Repeat from", message)
        self.assertNotIn("New versus", message)

    def test_formatter_contains_candidate_sections(self):
        with TemporaryDirectory() as directory:
            directory_path = Path(directory)
            cache = PriceCache(database_path=directory_path / "telegram.db")
            DataManager([FakeMarketDataSource()], minimum_bars=200, price_cache=cache).fetch_history(
                "COMI",
                date(2025, 1, 1),
                date(2026, 7, 27),
            )
            result = ScannerWorkflow(
                lookback_days=450,
                minimum_bars=200,
                source_name="fake_market_data",
                market_data_source=FakeMarketDataSource(),
                price_cache=cache,
                enable_consensus=False,
                enable_history=False,
            ).run(
                symbols=["COMI"],
                end_date=date(2026, 7, 27),
                report_path=directory_path / "ranking.csv",
                next_day_report_path=directory_path / "next.csv",
                swing_report_path=directory_path / "swing.csv",
                markdown_report_path=directory_path / "ranking.md",
                dashboard_report_path=directory_path / "dashboard.html",
            )

        message = TelegramReportFormatter().format_scanner_result(result, top_n=3)
        self.assertIn("PRAECURSOR-EGX", message.upper())
        self.assertIn("Only 0/3", message)


if __name__ == "__main__":
    unittest.main()
