"""Check how activity comparisons use last-known readings."""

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

    def test_stale_count_keeps_its_weight_and_its_quality_flag(self):
        for activity, score in (("quiet_studying", 67.5), ("socialising", 46.11)):
            with self.subTest(activity=activity):
                campus = self.campus(activity)
                self.assertEqual(campus.score, score)
                self.assertTrue(campus.provisional)
                occupancy = campus.factors["occupancy"]
                self.assertEqual(occupancy.status, "used")
                self.assertEqual(occupancy.observation.quality, "stale")
                self.assertTrue(occupancy.last_known)
                self.assertEqual(occupancy.suitability, 0)

    def test_default_ranking_also_uses_the_last_known_count(self):
        self.assertEqual(self.campus(comparison=False).score, 67.5)

    def test_unchanged_initial_zero_is_scored_with_its_full_weight(self):
        storage = self.storage
        self.storage = MemoryRecordStore()
        self.record("occupancy", 0, "people", age=601)
        self.storage.save([], [row for row in storage.get_latest("NM-01") if row.metric != "occupancy"])
        campus = self.campus()
        self.assertEqual(campus.score, 92.5)
        self.assertEqual(campus.factors["occupancy"].observation.value, 0)
        self.assertEqual(campus.factors["occupancy"].suitability, 1)

    def test_stale_environmental_value_is_also_used(self):
        self.record("noise", 100, "ADC counts", quality="stale")
        campus = self.campus()
        self.assertEqual(campus.score, 67.5)
        self.assertTrue(campus.factors["noise"].last_known)
        self.assertEqual(campus.factors["noise"].suitability, 1)

    def test_new_fresh_occupancy_restores_full_scoring(self):
        self.record("occupancy", 2, "people")
        campus = self.campus()
        self.assertEqual(campus.score, 92.5)
        self.assertFalse(campus.provisional)

    def test_zero_score_can_be_the_highest_score(self):
        self.record("noise", 2500, "ADC counts")
        self.record("light", 0, "ADC counts")
        self.record("temperature", 0, "C")
        self.record("humidity", 0, "%")

        result = get_recommendations(self.request, self.storage, "quiet_studying", comparison=True)
        self.assertEqual(result.assessments[0].score, 0)
        self.assertEqual(result.recommended_place_id, "NM-01")
