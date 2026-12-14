"""Check how the demo publisher resolves the station API URL."""

import contextlib
import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from naturematch.tools import publish_recommendation_demo as publisher


class RecommendationPublisherTests(unittest.TestCase):
    def test_empty_argument_and_environment_use_saved_api_url(self):
        with TemporaryDirectory() as directory:
            home = Path(directory)
            settings = home / ".config" / "naturematch" / "station.env"
            settings.parent.mkdir(parents=True)
            settings.write_text("API_URL=https://station.example\n", encoding="utf-8")
            with (
                patch.object(Path, "home", return_value=home),
                patch.dict(os.environ, {"API_URL": ""}, clear=True),
                patch("sys.argv", ["publish", "--api-url", "", "--station-id", "NM-02"]),
                patch.object(publisher, "post_ingestion_batch") as post,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(publisher.main(), 0)
            self.assertEqual(post.call_args.args[0], "https://station.example")

    def test_invalid_explicit_url_is_rejected_before_upload(self):
        with (
            patch("sys.argv", ["publish", "--api-url", "station.example", "--station-id", "NM-02"]),
            patch.object(publisher, "post_ingestion_batch") as post,
            contextlib.redirect_stderr(io.StringIO()) as errors,
            self.assertRaises(SystemExit) as result,
        ):
            publisher.main()
        self.assertEqual(result.exception.code, 2)
        self.assertIn("include http:// or https://", errors.getvalue())
        post.assert_not_called()
