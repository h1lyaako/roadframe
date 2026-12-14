from pathlib import Path
import shutil
import tempfile
import unittest

from analysis import video_info
from roadframe_cli import scan_folder

ROOT = Path(__file__).resolve().parents[1]
RU = ROOT / "test-videos-ru"


class BatchCliTests(unittest.TestCase):
    def test_scan_folder_exports_clips_and_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "archive"
            out = Path(folder) / "output"
            src.mkdir()
            (src / "broken.mp4").write_bytes(b"not a video")
            shutil.copy(RU / "07-trekhgorny-control.mp4", src / "1.mp4")
            shutil.copy(RU / "03-chelyabinsk.mp4", src / "2.mp4")

            summary = scan_folder(src, out_dir=out, before=1.5, after=2.5, export_clips=True)
            self.assertEqual(summary["files_processed"], 2)
            self.assertEqual(summary["files_skipped"], 1)
            self.assertEqual(summary["events_found"], 1)
            self.assertEqual(summary["clips_exported"], 1)
            self.assertGreater(summary["saved_viewing_percent"], 80.0)
            self.assertTrue((out / "report.json").is_file())
            self.assertTrue((out / "report.txt").is_file())
            clips = list((out / "clips").glob("*.mp4"))
            self.assertEqual(len(clips), 1)
            info = video_info(clips[0])
            self.assertTrue(info.browser_ready)
            self.assertAlmostEqual(info.duration, 4.0, delta=0.25)
