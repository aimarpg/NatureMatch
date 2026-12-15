"""Replay synthetic pair records through the standalone entrance counter."""

import contextlib
import io
import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from naturematch.tools.count_people import main

CLEAR = (100, 120)
A = (50, 120)
BOTH = (50, 60)
B = (100, 60)


class PeopleCounterTests(unittest.TestCase):
    def replay(self, pairs, *, interval=200, initial=0, times=None, pins=(5, 18), extra=(), calibrate=False):
        start = datetime(2026, 1, 1, tzinfo=UTC)
        records = []
        for index, (a, b) in enumerate(pairs):
            elapsed = times[index] if times is not None else index * interval
            ts = (start + timedelta(milliseconds=elapsed)).isoformat()
            records.append(json.dumps({
                "station_id": "simulated-test",
                "ts": ts,
                "sensors": [
                    {"pin_bcm": pin, "ts": ts, "distance": {"value": value, "unit": "cm"},
                     "quality": "missing" if value is None else "experimental"}
                    for pin, value in zip(pins, (a, b))
                ],
            }))
        output = io.StringIO()
        with (
            patch("sys.stdin", io.StringIO("\n".join(records))),
            contextlib.redirect_stdout(output),
        ):
            thresholds = ["--auto-calibrate"] if calibrate else [
                "--a-enter-cm", "65", "--a-clear-cm", "75",
                "--b-enter-cm", "80", "--b-clear-cm", "90",
            ]
            code = main(["--initial-count", str(initial), *thresholds, *extra])
        return code, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_auto_calibration_uses_separate_means_and_clears_near_the_baseline(self):
        background = [(98, 118)] * 5 + [(102, 122)] * 5
        code, rows = self.replay(
            [CLEAR, (None, 120), *background, A, BOTH, (91, 60), (91, 109)],
            calibrate=True,
        )
        self.assertEqual(code, 0)
        self.assertEqual([row["zone"] for row in rows], ["a", "both", "b", "clear"])
        self.assertEqual(rows[-1]["crossing"], "in")
        self.assertEqual(rows[-1]["occupancy"]["value"], 1)

    def test_auto_calibration_rejects_unusable_clear_distances(self):
        for background in ([(100, 3.4)] * 10, [CLEAR] * 9):
            with self.subTest(background=background), contextlib.redirect_stderr(io.StringIO()) as stderr:
                code, rows = self.replay(background, calibrate=True)
                self.assertEqual(code, 1)
                self.assertEqual(rows, [])
                self.assertIn("Calibration failed", stderr.getvalue())

    def test_auto_calibration_accepts_variable_readings_after_a_long_wait(self):
        background = [(60, 120), (140, 120)] * 5
        code, rows = self.replay(
            [(None, 120)] * 31 + background + [A, BOTH, B, CLEAR], calibrate=True,
        )
        self.assertEqual(code, 0)
        self.assertEqual(rows[-1]["crossing"], "in")

    def test_recorded_entry_with_isolated_invalid_echoes(self):
        # Replay the crossing at 17:35:40.841 UTC after calibrating on clear readings.
        background = [(94.3, 95.7)] * 10
        code, rows = self.replay(
            [*background, (94.3, 95.8), (66.7, 95.7), (None, 54.5), (71.3, 52.1),
             (72.6, None), (94.6, 54.2), (94.3, 95.7), (94.2, 95.7)],
            times=[*(1705 + index * 213 for index in range(10)),
                   3835, 4047, 4282, 4491, 4728, 4938, 5151, 5364],
            calibrate=True,
        )
        self.assertEqual([row["zone"] for row in rows],
                         ["clear", "a", "unknown", "both", "unknown", "b", "clear", "clear"])
        self.assertEqual([row["crossing"] for row in rows if row["crossing"]], ["in"])
        self.assertEqual(rows[6]["crossing"], "in")
        self.assertEqual(rows[-1]["occupancy"], {"value": 1, "unit": "people", "quality": "stale"})
        self.assertEqual(code, 1)

    def test_recorded_exit_with_moderate_distance_drops(self):
        # Replay the crossing at 17:37:23.088 UTC after calibrating on clear readings.
        background = [(94.3, 95.7)] * 10
        code, rows = self.replay(
            [*background, (94.7, 95.7), (94.3, 58.8), (94.6, 57.2), (94.3, 56.4),
             (94.3, 56.7), (62.1, 54), (56.3, 74), (63.7, 95.7), (56.9, 95.6),
             (94.6, 95.7), (94.2, 95.7)],
            times=[*(7449 + index * 213 for index in range(10)),
                   9579, 9790, 10001, 10211, 10422, 10631, 10840, 11051, 11262, 11475, 11688],
            initial=1,
            calibrate=True,
        )
        self.assertEqual(code, 0)
        self.assertEqual([row["crossing"] for row in rows if row["crossing"]], ["out"])
        self.assertEqual(rows[-2]["crossing"], "out")
        self.assertEqual(rows[-1]["occupancy"]["value"], 0)

    def test_invalid_echoes_do_not_substitute_for_crossing_phases(self):
        for passage in (
            (A, (None, 60), (50, None), BOTH, B),  # Consecutive partial pairs
            (A, (None, None), BOTH, B),  # Neither zone is readable
            (A, BOTH, (None, 60)),  # No valid last single-zone phase
            (A, (None, 60), BOTH, A),  # Reversal after the partial pair
        ):
            with self.subTest(passage=passage):
                code, rows = self.replay([CLEAR, *passage, CLEAR, A, BOTH, B, CLEAR])
                self.assertEqual(code, 1)
                self.assertEqual(
                    [row["crossing"] for row in rows if row["crossing"] in ("in", "out")],
                    ["in"],
                )
                self.assertEqual(rows[-1]["crossing"], "in")
                self.assertEqual(rows[-1]["occupancy"]["quality"], "stale")

    def test_counts_with_pins_from_station_config(self):
        with TemporaryDirectory() as directory:
            config = Path(directory) / "station.yaml"
            config.write_text("ultrasonic: {a_pin_bcm: 17, b_pin_bcm: 27}\n")
            code, rows = self.replay(
                [CLEAR, A, BOTH, B, CLEAR], pins=(17, 27), extra=("--config", str(config))
            )
        self.assertEqual(code, 0)
        self.assertEqual(rows[-1]["crossing"], "in")

    def test_counts_full_crossings_at_different_speeds(self):
        for interval in (200, 450):
            with self.subTest(interval=interval):
                code, rows = self.replay(
                    [CLEAR, A, A, BOTH, B, B, CLEAR, CLEAR, B, BOTH, A, CLEAR],
                    interval=interval, initial=4,
                )
                self.assertEqual(code, 0)
                self.assertEqual(
                    [r["crossing"] for r in rows if r["crossing"] in ("in", "out")],
                    ["in", "out"],
                )
                self.assertEqual([r["occupancy"]["value"] for r in rows[5:8]], [4, 5, 5])
                self.assertEqual(rows[-1]["occupancy"]["value"], 4)
                self.assertEqual(rows[-1]["occupancy"]["quality"], "experimental")

    def test_summary_labels_entries_and_exits_with_the_resulting_count(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main([
                "--simulate", "--summary", "--initial-count", "0",
                "--a-enter-cm", "65", "--a-clear-cm", "75",
                "--b-enter-cm", "80", "--b-clear-cm", "90",
            ])
        self.assertEqual(code, 0)
        crossings = [line for line in output.getvalue().splitlines() if line.startswith(("ENTRY", "EXIT"))]
        self.assertEqual(len(crossings), 2)
        self.assertRegex(crossings[0], r"^ENTRY .* estimated occupancy 1 \[simulated\]$")
        self.assertRegex(crossings[1], r"^EXIT .* estimated occupancy 0 \[simulated\]$")

    def test_reversal_partial_crossing_and_ambiguous_start_are_ignored(self):
        code, rows = self.replay(
            [B, BOTH, A, CLEAR, A, BOTH, B, BOTH, A, CLEAR, A, CLEAR, BOTH, CLEAR]
        )
        self.assertEqual(code, 0)
        self.assertTrue(all(r["occupancy"]["value"] == 0 for r in rows))
        self.assertIn("incomplete", [r["crossing"] for r in rows])
        self.assertFalse(any(r["crossing"] in ("in", "out") for r in rows))

    def test_counts_a_missed_single_zone_or_a_return_to_overlap(self):
        for first, last, direction, expected_count in ((A, B, "in", 5), (B, A, "out", 3)):
            for passage in ((BOTH, last), (first, BOTH), (first, BOTH, last, BOTH, last),
                            (BOTH, last, BOTH, last)):
                with self.subTest(direction=direction, passage=passage):
                    code, rows = self.replay([CLEAR, *passage, CLEAR], initial=4)
                    self.assertEqual(code, 0)
                    self.assertEqual([row["crossing"] for row in rows if row["crossing"]], [direction])
                    self.assertEqual(rows[-1]["occupancy"]["value"], expected_count)

    def test_conflicting_directions_and_crossings_without_overlap_are_ignored(self):
        for passage in ((A, B), (B, A), (A, BOTH, A), (B, BOTH, B), (BOTH, A, BOTH, B)):
            with self.subTest(passage=passage):
                code, rows = self.replay([CLEAR, *passage, CLEAR], initial=4)
                self.assertEqual(code, 0)
                self.assertIn("incomplete", [row["crossing"] for row in rows])
                self.assertEqual(rows[-1]["occupancy"]["value"], 4)

    def test_long_pause_discards_crossing_and_resynchronizes_on_clear(self):
        code, rows = self.replay(
            [CLEAR, A, BOTH, *([B] * 6), CLEAR, A, BOTH, B, CLEAR], interval=450
        )
        self.assertEqual(code, 0)
        self.assertEqual(rows[9]["occupancy"]["value"], 0)
        self.assertEqual(rows[-1]["crossing"], "in")

    def test_distances_between_thresholds_keep_previous_state(self):
        _, rows = self.replay([CLEAR, A, (70, 60), (100, 85), CLEAR])
        self.assertEqual([r["zone"] for r in rows], ["clear", "a", "both", "b", "clear"])
        self.assertEqual(rows[-1]["crossing"], "in")

    def test_missing_or_out_of_range_echo_is_unknown_and_count_stays_stale(self):
        for distance in (None, 0, 351):
            with self.subTest(distance=distance):
                code, rows = self.replay([CLEAR, A, (distance, 60), B, CLEAR])
                self.assertEqual(code, 1)
                self.assertEqual(rows[2]["zone"], "unknown")
                self.assertEqual(rows[-1]["occupancy"]["quality"], "stale")
                self.assertEqual(rows[-1]["occupancy"]["value"], 0)

    def test_sampling_gap_discards_crossing_and_marks_count_stale(self):
        code, rows = self.replay(
            [CLEAR, A, BOTH, B, CLEAR], times=[0, 200, 1000, 1200, 1400]
        )
        self.assertEqual(code, 1)
        self.assertIsNone(rows[-1]["crossing"])
        self.assertEqual(rows[-1]["occupancy"]["quality"], "stale")
        self.assertEqual(rows[-1]["occupancy"]["value"], 0)

    def test_exit_from_zero_flags_reconciliation(self):
        code, rows = self.replay([CLEAR, B, BOTH, A, CLEAR])
        self.assertEqual(code, 1)
        self.assertEqual(rows[-1]["crossing"], "out")
        self.assertEqual(rows[-1]["occupancy"], {"value": 0, "quality": "stale", "unit": "people"})

    def test_api_option_queues_initial_snapshot_and_confirmed_crossing(self):
        start = datetime(2026, 1, 1, tzinfo=UTC)
        pairs = [CLEAR, A, BOTH, B, CLEAR]
        records = []
        for index, (a, b) in enumerate(pairs):
            ts = (start + timedelta(milliseconds=index * 200)).isoformat()
            records.append(json.dumps({
                "station_id": "physical-station",
                "ts": ts,
                "sensors": [
                    {"pin_bcm": pin, "ts": ts, "distance": {"value": value, "unit": "cm"},
                     "quality": "experimental"}
                    for pin, value in [(5, a), (18, b)]
                ],
            }))

        with (
            patch("sys.stdin", io.StringIO("\n".join(records))),
            contextlib.redirect_stdout(io.StringIO()),
            patch("naturematch.tools.count_people.SQLiteOutbox") as outbox_factory,
            patch("naturematch.tools.count_people.OutboxSender") as sender_factory,
        ):
            outbox_factory.return_value.pending.return_value = []
            code = main([
                "--initial-count", "0",
                "--a-enter-cm", "65", "--a-clear-cm", "75",
                "--b-enter-cm", "80", "--b-clear-cm", "90",
                "--api-url", "http://127.0.0.1:8000",
                "--outbox", "unused.sqlite3",
            ])

        self.assertEqual(code, 0)
        sender = sender_factory.return_value
        sender.start.assert_called_once()
        sender.stop.assert_called_once()
        self.assertEqual(sender.enqueue.call_count, 2)

        initial_batch, crossing_batch = (
            call.args[0] for call in sender.enqueue.call_args_list
        )
        self.assertEqual(initial_batch.events, [])
        self.assertEqual(initial_batch.observations[0].value, 0)
        self.assertEqual(crossing_batch.events[0].direction, "in")
        self.assertEqual(crossing_batch.events[0].station_id, "physical-station")
        self.assertEqual(crossing_batch.observations[0].value, 1)
        outbox_factory.assert_called_once_with("unused.sqlite3")

    def test_simulation_sends_labeled_initial_entry_and_exit_batches(self):
        output = io.StringIO()
        with (
            contextlib.redirect_stdout(output),
            patch("naturematch.tools.count_people.SQLiteOutbox") as outbox_factory,
            patch("naturematch.tools.count_people.OutboxSender") as sender_factory,
        ):
            outbox_factory.return_value.pending.return_value = []
            code = main([
                "--simulate", "--demo-station-id", "NM-01",
                "--initial-count", "0",
                "--a-enter-cm", "65", "--a-clear-cm", "75",
                "--b-enter-cm", "80", "--b-clear-cm", "90",
                "--api-url", "http://station-api",
            ])

        self.assertEqual(code, 0)
        outbox_factory.assert_called_once_with("data/demo-crossings-outbox.sqlite3")
        batches = [call.args[0] for call in sender_factory.return_value.enqueue.call_args_list]
        self.assertEqual([event.direction for batch in batches for event in batch.events],
                         ["in", "out"])
        self.assertTrue(all(event.station_id == "NM-01" for batch in batches for event in batch.events))
        observations = [batch.observations[0] for batch in batches]
        self.assertEqual([row.value for row in observations], [0, 1, 0])
        self.assertTrue(all(row.quality == "simulated" for row in observations))
        self.assertTrue(all(row.station_id == "NM-01" for row in observations))
        last_line = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual(last_line["crossing"], "out")

    def test_upload_mode_reports_pending_batches(self):
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()) as errors,
            patch("naturematch.tools.count_people.SQLiteOutbox") as outbox_factory,
            patch("naturematch.tools.count_people.OutboxSender"),
        ):
            outbox_factory.return_value.pending.return_value = [(1, "batch")]
            code = main([
                "--simulate",
                "--initial-count", "0",
                "--a-enter-cm", "65", "--a-clear-cm", "75",
                "--b-enter-cm", "80", "--b-clear-cm", "90",
                "--api-url", "http://station-api",
            ])

        self.assertEqual(code, 1)
        self.assertIn("Pending batches remain", errors.getvalue())

    def test_api_option_refreshes_an_unchanged_count_without_clearing_stale_quality(self):
        for pairs, quality, expected_batches in (
            ([CLEAR] * 301, "experimental", 2),
            ([CLEAR, (None, 120), *([CLEAR] * 300)], "stale", 3),
        ):
            with (
                self.subTest(quality=quality),
                patch("naturematch.tools.count_people.OutboxSender") as sender_factory,
                patch("naturematch.tools.count_people.SQLiteOutbox"),
            ):
                self.replay(pairs, initial=3, extra=("--api-url", "http://127.0.0.1:8000"))

            batches = [call.args[0] for call in sender_factory.return_value.enqueue.call_args_list]
            self.assertEqual(len(batches), expected_batches)
            first, last = batches[0].observations[0], batches[-1].observations[0]
            self.assertEqual(last.value, 3)
            self.assertEqual(last.quality, quality)
            self.assertGreaterEqual(last.ts - first.ts, timedelta(minutes=1))
            self.assertTrue(all(not batch.events for batch in batches))
