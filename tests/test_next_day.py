import unittest
from datetime import datetime, timedelta
from math import isnan
from unittest.mock import patch

from praecursor.core.price_bar import PriceBar
from praecursor.core.stock import Stock
from praecursor.scoring.next_day import calculate_next_day_prediction
from praecursor.scoring.opportunity_score import OpportunityScore, OpportunityScorer
from praecursor.scoring.vpoc import VPOCIndicator
from helpers import build_stock


class NextDayPredictionTests(unittest.TestCase):
    @staticmethod
    def _stock_with_closes(closes):
        start = datetime(2026, 1, 1)
        history = [
            PriceBar(
                date=start + timedelta(days=i),
                open=close,
                high=close * 1.01,
                low=close * 0.99,
                close=close,
                volume=1_000,
            )
            for i, close in enumerate(closes)
        ]
        return Stock(symbol="TEST", company="Test", history=history)

    @staticmethod
    def _base_score(stock, vpoc_value):
        return OpportunityScore(
            symbol="TEST",
            company="Test",
            latest_close=stock.history[-1].close,
            total_score=80,
            max_score=100,
            indicator_values={"VPOC_Distance": vpoc_value},
            stock=stock,
        )

    def _prediction(self, stock, vpoc_value):
        score = self._base_score(stock, vpoc_value)
        with patch("praecursor.ml.prediction.predict_validated", return_value=(None, {})):
            return calculate_next_day_prediction(score)

    def test_overhead_vpoc_and_same_bin_hvn_are_observational_only(self):
        stock = self._stock_with_closes([100.0] * 99 + [98.0])
        vpoc = VPOCIndicator().calculate(stock).value

        self.assertEqual(vpoc["VPOC_Above"], 1.0)
        self.assertEqual(vpoc["Overhead_HVN"], 1.0)
        prediction = self._prediction(stock, vpoc)

        self.assertEqual(prediction.score, 80.0)
        warnings = [reason for reason in prediction.reasons if "VOLUME PROFILE" in reason]
        self.assertEqual(len(warnings), 1)
        self.assertIn("VPOC/HVN", warnings[0])
        self.assertIn("no next-day score adjustment", warnings[0])

    def test_far_overhead_vpoc_is_observational_only(self):
        stock = self._stock_with_closes([100.0] * 99 + [90.0])
        vpoc = VPOCIndicator().calculate(stock).value

        self.assertEqual(vpoc["VPOC_Above"], 1.0)
        self.assertEqual(vpoc["Overhead_HVN"], 0.0)
        prediction = self._prediction(stock, vpoc)

        self.assertEqual(prediction.score, 80.0)
        warnings = [reason for reason in prediction.reasons if "VOLUME PROFILE" in reason]
        self.assertEqual(len(warnings), 1)
        self.assertIn("VPOC resistance", warnings[0])

    def test_missing_vpoc_has_no_penalty_or_warning(self):
        stock = self._stock_with_closes([100.0] * 99)
        vpoc = VPOCIndicator().calculate(stock).value

        self.assertTrue(isnan(vpoc))
        prediction = self._prediction(stock, vpoc)

        self.assertEqual(prediction.score, 80.0)
        self.assertFalse(any("VOLUME PROFILE" in reason for reason in prediction.reasons))

    def test_standalone_overhead_hvn_is_observational_only(self):
        stock = self._stock_with_closes([96.0] * 49 + [102.0] * 30 + [98.0] * 20 + [100.0])
        vpoc = VPOCIndicator().calculate(stock).value

        self.assertEqual(vpoc["VPOC_Above"], 0.0)
        self.assertEqual(vpoc["Overhead_HVN"], 1.0)
        prediction = self._prediction(stock, vpoc)

        self.assertEqual(prediction.score, 80.0)
        warnings = [reason for reason in prediction.reasons if "VOLUME PROFILE" in reason]
        self.assertEqual(len(warnings), 1)
        self.assertIn("HVN resistance", warnings[0])

    def test_next_day_prediction_returns_label_and_reasons(self):
        stock = build_stock(symbol="TEST", days=300, daily_change=0.2, volume_step=25)
        score = OpportunityScorer().score(stock)
        prediction = calculate_next_day_prediction(
            score,
            consensus_accepted=True,
            consensus_confidence=40,
            data_quality_score=90,
        )

        self.assertGreaterEqual(prediction.score, 0)
        self.assertLessEqual(prediction.score, 100)
        self.assertTrue(prediction.label)
        self.assertTrue(prediction.reasons)


if __name__ == "__main__":
    unittest.main()
