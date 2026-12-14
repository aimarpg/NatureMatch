"""Check which readings the activity comparison may omit."""

import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from naturematch.assessment.config import RecommendationConfig
from naturematch.common.models import Observation
from naturematch.service.api.routes import get_recommendations
from naturematch.service.storage.memory import MemoryRecordStore


class RecommendationComparisonTests(unittest.TestCase):
    def setUp(self):
        config = RecommendationConfig.load(Path(__file__).resolve().parents[2] / "config")
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(recommendations=config)))
        self.storage = MemoryRecordStore()
        self.now = datetime.now(UTC)
        self.record("occupancy", 40, "people", quality="stale")
        self.record("noise", 100, "ADC counts")
        self.record("light", 250, "ADC counts")
        self.record("temperature", 22, "C")
        self.record("humidity", 52, "%")

    def record(self, metric, value, unit, *, quality="experimental", age=0):
        reading = Observation(
            station_id="NM-01", metric=metric, value=value, unit=unit, quality=quality,
            ts=self.now - timedelta(seconds=age),
        )
        self.storage.save([], [reading])

    def campus(self, activity="quiet_studying", *, comparison=True):
        result = get_recommendations(self.request, self.storage, activity, comparison=comparison)
        return next(place for place in result.assessments if place.station_id == "NM-01")

    def test_comparison_scores_the_remaining_factors_and_marks_the_score_provisional(self):
        for activity, score in (("quiet_studying", 90.0), ("socialising", 83.84)):
            with self.subTest(activity=activity):
                campus = self.campus(activity)
                self.assertEqual(campus.score, score)
                self.assertTrue(campus.provisional)
                self.assertEqual(campus.factors["occupancy"].status, "stale")
                self.assertIsNone(campus.factors["occupancy"].suitability)
                self.assertIn("occupancy: stale, excluded from score", campus.reasons)

    def test_default_ranking_still_requires_fresh_occupancy(self):
        self.assertIsNone(self.campus(comparison=False).score)

    def test_expired_occupancy_can_also_be_excluded(self):
        storage = self.storage
        self.storage = MemoryRecordStore()
        self.record("occupancy", 40, "people", age=601)
        self.storage.save([], [row for row in storage.get_latest("NM-01") if row.metric != "occupancy"])
        self.assertTrue(self.campus().provisional)

    def test_other_stale_factors_still_prevent_a_score(self):
        self.record("noise", 100, "ADC counts", quality="stale")
        campus = self.campus()
        self.assertIsNone(campus.score)
        self.assertFalse(campus.provisional)

    def test_new_fresh_occupancy_restores_full_scoring(self):
        self.record("occupancy", 2, "people")
        campus = self.campus()
        self.assertEqual(campus.score, 92.5)
        self.assertFalse(campus.provisional)
