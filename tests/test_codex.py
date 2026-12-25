import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from codex_review import detail, review_codex
from roadframe_cli import scan_folder
from server import process


class CodexTests(unittest.TestCase):
    @patch("codex_review.samples")
    def test_description_and_frame_bounds(self, samples):
        samples.return_value = [(t, np.zeros((8, 8, 3), np.uint8)) for t in (15.25, 15.5)]
        client = Mock()
        data = dict(status="visible_consequences", first=15.25, last=15.5,
                    location="Слева", description="Видны обломки.")
        client.ask.return_value = data
        event = detail(client, None, 29, 15)
        self.assertEqual(event["interval"], [15.25, 15.5])
        self.assertEqual(event["location"], "Слева")
        self.assertEqual(event["description"], data["description"])
        self.assertEqual(event["status"], "visible_consequences")
        for invalid in [dict(first=112), dict(last=None), dict(location="")]:
            client.ask.return_value = {**data, **invalid}
            with self.assertRaises(ValueError):
                detail(client, None, 29, 15)
        client.ask.return_value = dict(status="ordinary")
        self.assertIsNone(detail(client, None, 29, 15))

    @patch("server.scan_archive")
    @patch("server.review_codex")
    @patch("server.video_info")
    def test_long_video_keeps_selected_mode(self, info, review, local):
        info.return_value = Mock(duration=180, native_mime="video/mp4")
        review.return_value = dict(events=[], model="Codex")
        job = dict(source=Path("long.mp4"), folder=None, view=dict(mode="codex"))
        process(job)
        self.assertEqual(job["view"]["effectiveMode"], "codex")
        self.assertEqual(job["view"]["status"], "ready")
        local.assert_not_called()
        review.side_effect = ValueError("Лимит исчерпан")
        process(job)
        self.assertEqual(job["view"]["status"], "error")
        self.assertIn("Лимит", job["view"]["error"])
        local.assert_not_called()

    @patch("codex_review.detail", return_value=dict(time=47))
    @patch("codex_review.CodexReview")
    @patch("codex_review.samples", return_value=[(0, np.zeros((8, 8, 3), np.uint8))])
    def test_overlapping_windows(self, samples, client, check):
        client.return_value.ask.side_effect = [
            dict(images_visible=True, candidates=times) for times in ([47], [47], [])
        ]
        result = review_codex(None, 123, None, lambda *_: None)
        self.assertEqual([x.args[1:3] for x in samples.call_args_list], [(0, 48), (46, 48), (92, 31)])
        check.assert_called_once()
        self.assertEqual(result["events"], [dict(time=47)])

    @patch("roadframe_cli.video_info", return_value=Mock(duration=27))
    @patch("roadframe_cli.analyze", return_value=[])
    def test_no_marks_is_not_full_savings(self, analyze, info):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)
            (source / "file.mp4").touch()
            report = scan_folder(source, source / "out")
            self.assertIsNone(report["saved_viewing_percent"])
            self.assertIn("не исключает ДТП", (source / "out/report.txt").read_text(encoding="utf-8"))
