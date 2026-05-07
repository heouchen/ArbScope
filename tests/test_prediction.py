from __future__ import annotations

import unittest

from money_maker.prediction import SpreadPredictor


class PredictionTest(unittest.TestCase):
    def test_prediction_confidence_increases_for_persistent_spreads(self) -> None:
        predictor = SpreadPredictor(window=20, threshold_bps=5)
        first = predictor.update("BTC|A|B", 6)
        last = first
        for value in [7, 8, 9, 10, 11]:
            last = predictor.update("BTC|A|B", value)

        self.assertGreater(last.confidence, first.confidence)
        self.assertEqual(last.direction, "improving")
        self.assertGreater(last.expected_net_spread_bps, 10)


if __name__ == "__main__":
    unittest.main()
