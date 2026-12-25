"""Offline tests for scripts/number."""
import contextlib
import datetime as dt
import importlib.machinery
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / "number"


def load_number():
    loader = importlib.machinery.SourceFileLoader("ward_number", str(SCRIPT))
    spec = importlib.util.spec_from_loader("ward_number", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


NOW = dt.datetime(2026, 12, 25, 12, 0, 0, tzinfo=dt.timezone.utc)
FIRST = NOW - dt.timedelta(days=30)


def ago(days, hours=0):
    return NOW - dt.timedelta(days=days, hours=hours)


class NumberTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_number()

    def test_old_release_crawl_87_to_0(self):
        snaps = [(ago(14), 100), (ago(7), 100), (NOW, 187)]
        tag_snaps = [
            (ago(7), "v2.0", {"v1.0": 50, "v2.0": 50}),
            (NOW, "v2.0", {"v1.0": 137, "v2.0": 50}),
        ]
        cur, prev, c_cur, c_prev = self.mod.compute_users(NOW, 187, FIRST, snaps, [], tag_snaps)
        self.assertEqual((cur, prev, c_cur, c_prev), (0, 0, 87, 0))

    def test_latest_release_3_to_3(self):
        snaps = [(ago(14), 100), (ago(7), 100), (NOW, 103)]
        tag_snaps = [
            (ago(7), "v2.0", {"v1.0": 50, "v2.0": 50}),
            (NOW, "v2.0", {"v1.0": 50, "v2.0": 53}),
        ]
        cur, prev, c_cur, c_prev = self.mod.compute_users(NOW, 103, FIRST, snaps, [], tag_snaps)
        self.assertEqual((cur, prev, c_cur, c_prev), (3, 0, 0, 0))

    def test_latest_changes_between_snapshots(self):
        snaps = [(ago(14), 100), (ago(7), 100), (NOW, 120)]
        tag_snaps = [
            (ago(2), "v2.0", {"v1.0": 40, "v2.0": 60}),
            (NOW, "v3.0", {"v1.0": 50, "v2.0": 64, "v3.0": 6}),
        ]
        cur, prev, c_cur, c_prev = self.mod.compute_users(NOW, 120, FIRST, snaps, [], tag_snaps)
        self.assertEqual((cur, prev, c_cur, c_prev), (10, 0, 10, 0))

    def test_newly_published_release_not_subtracted(self):
        snaps = [(ago(14), 100), (ago(7), 100), (NOW, 107)]
        tag_snaps = [
            (ago(2), "v2.0", {"v1.0": 40, "v2.0": 60}),
            (NOW, "v2.0", {"v1.0": 40, "v2.0": 60, "v2.1-rc1": 7}),
        ]
        cur, prev, c_cur, c_prev = self.mod.compute_users(NOW, 107, FIRST, snaps, [], tag_snaps)
        self.assertEqual((cur, prev, c_cur, c_prev), (7, 0, 0, 0))

    def test_crawl_outside_window_and_in_prev_window(self):
        snaps = [(ago(14), 150), (ago(7), 170), (NOW, 175)]
        tag_snaps = [
            (ago(20), "v2.0", {"v1.0": 10, "v2.0": 90}),
            (ago(15), "v2.0", {"v1.0": 60, "v2.0": 90}),  # +50 before prev window
            (ago(10), "v2.0", {"v1.0": 75, "v2.0": 95}),  # +15 in prev window
            (NOW, "v2.0", {"v1.0": 70, "v2.0": 105}),     # -5 clamped to 0 in cur
        ]
        cur, prev, c_cur, c_prev = self.mod.compute_users(NOW, 175, FIRST, snaps, [], tag_snaps)
        self.assertEqual((cur, prev, c_cur, c_prev), (5, 5, 0, 15))

    def test_no_or_single_tag_history(self):
        snaps = [(ago(14), 100), (ago(7), 110), (NOW, 125)]
        self.assertEqual(self.mod.compute_users(NOW, 125, FIRST, snaps, [], []), (15, 10, 0, 0))
        one = [(NOW, "v2.0", {"v1.0": 50, "v2.0": 75})]
        self.assertEqual(self.mod.compute_users(NOW, 125, FIRST, snaps, [], one), (15, 10, 0, 0))

    def test_corrupted_lines_skipped(self):
        text = "\n".join([
            "not-a-valid-line",
            f"{ago(7).isoformat()}\tv2.0\t{{\"v1.0\": 10, \"v2.0\": 20}}",
            "2026-12-20T00:00:00\tv2.0\t{\"v1.0\": 99}",  # naive timestamp
            f"{ago(3).isoformat()}\tv2.0\t{{bad json",
            f"{ago(2).isoformat()}\tv2.0\t[1, 2, 3]",
            f"{ago(1).isoformat()}\tv2.0\t{{\"v1.0\": true}}",
            f"{NOW.isoformat()}\tv2.0\t{{\"v1.0\": 25, \"v2.0\": 23}}",
        ])
        parsed = self.mod.parse_tag_snapshots(text)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(self.mod.old_release_crawl(parsed, ago(7), NOW), 15)

    def test_self_downloads_still_subtracted(self):
        snaps = [(ago(14), 100), (ago(7), 110), (NOW, 130)]
        tag_snaps = [
            (ago(7), "v2.0", {"v1.0": 50, "v2.0": 60}),
            (NOW, "v2.0", {"v1.0": 60, "v2.0": 70}),
        ]
        mine = [ago(10), ago(1), ago(1)]
        cur, prev, c_cur, c_prev = self.mod.compute_users(NOW, 130, FIRST, snaps, mine, tag_snaps)
        self.assertEqual((cur, prev, c_cur, c_prev), (8, 9, 10, 0))

    def test_summarize_releases_picks_latest_stable(self):
        rels = [
            {
                "tag_name": "v1.0", "draft": False, "prerelease": False,
                "published_at": "2026-12-01T00:00:00Z",
                "assets": [{"name": "ward-arm64.tar.gz", "download_count": 10}, {"name": "sha.txt", "download_count": 99}],
            },
            {
                "tag_name": "v2.0", "draft": False, "prerelease": False,
                "published_at": "2026-12-10T00:00:00Z",
                "assets": [{"name": "ward-arm64.tar.gz", "download_count": 5}],
            },
            {
                "tag_name": "v3.0-rc1", "draft": False, "prerelease": True,
                "published_at": "2026-12-20T00:00:00Z",
                "assets": [{"name": "ward-arm64.tar.gz", "download_count": 2}],
            },
            {
                "tag_name": "v3.0", "draft": True, "prerelease": False,
                "published_at": "2026-12-21T00:00:00Z",
                "assets": [{"name": "ward-arm64.tar.gz", "download_count": 0}],
            },
        ]
        total, first, latest, by_tag = self.mod.summarize_releases(rels)
        self.assertEqual(total, 17)
        self.assertEqual(first, dt.datetime(2026, 12, 1, 0, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(latest, "v2.0")
        self.assertEqual(by_tag, {"v1.0": 10, "v2.0": 5, "v3.0-rc1": 2, "v3.0": 0})

    def test_main_writes_files_and_formats_output(self):
        rels = [
            {
                "tag_name": "v2.0", "draft": False, "prerelease": False,
                "published_at": "2026-12-10T00:00:00Z",
                "assets": [{"name": "ward.tar.gz", "download_count": 53}],
            },
            {
                "tag_name": "v1.0", "draft": False, "prerelease": False,
                "published_at": "2026-12-01T00:00:00Z",
                "assets": [{"name": "ward.tar.gz", "download_count": 137}],
            },
        ]
        with tempfile.TemporaryDirectory() as d:
            base = pathlib.Path(d)
            state = base / "downloads.tsv"
            self_tsv = base / "self.tsv"
            by_tag = base / "downloads-by-tag.tsv"
            state.write_text(f"{ago(14).isoformat()}\t100\n{ago(7).isoformat()}\t100\n")
            by_tag.write_text(f"{ago(7).isoformat()}\tv2.0\t{{\"v1.0\": 50, \"v2.0\": 50}}\n")

            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.mod.main(state, self_tsv, by_tag, fetch_releases=lambda: rels, now=NOW)

            payload = json.loads(out.getvalue())
            self.assertEqual(payload, {"asof": NOW.isoformat(), "values": {"users": {"cur": 3, "prev": 0}}})
            self.assertEqual(len(err.getvalue().strip().splitlines()), 1)
            self.assertIn("87", err.getvalue())

            tag_lines = by_tag.read_text().splitlines()
            self.assertEqual(len(tag_lines), 2)
            ts_str, latest_str, counts_str = tag_lines[1].split("\t")
            self.assertEqual(ts_str, NOW.isoformat())
            self.assertEqual(latest_str, "v2.0")
            self.assertEqual(counts_str, '{"v1.0": 137, "v2.0": 53}')


if __name__ == "__main__":
    unittest.main()
