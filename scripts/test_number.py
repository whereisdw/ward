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
            err_lines = err.getvalue().strip().splitlines()
            self.assertEqual(len(err_lines), 3)
            self.assertIn("87", err_lines[0])
            self.assertIn("못 잼", err_lines[1])
            self.assertIn(NOW.isoformat(), err_lines[1])
            self.assertIn("우리 확인용 제외=0 (install=0, brew=0)", err_lines[2])
            self.assertIn("구판 크롤 제외=87", err_lines[2])
            self.assertIn("기존 손님 재다운로드 추정(다중 릴리스 최대)=0", err_lines[2])

            tag_lines = by_tag.read_text().splitlines()
            self.assertEqual(len(tag_lines), 2)
            ts_str, latest_str, counts_str = tag_lines[1].split("\t")
            self.assertEqual(ts_str, NOW.isoformat())
            self.assertEqual(latest_str, "v2.0")
            self.assertEqual(counts_str, '{"v1.0": 137, "v2.0": 53}')

            by_asset = base / "downloads-by-asset.tsv"
            asset_lines = by_asset.read_text().splitlines()
            self.assertEqual(len(asset_lines), 1)
            a_ts, a_latest, a_counts = asset_lines[0].split("\t")
            self.assertEqual(a_ts, NOW.isoformat())
            self.assertEqual(a_latest, "v2.0")
            self.assertEqual(
                json.loads(a_counts),
                {
                    "v1.0": {"tar.gz": 137, "tar.gz.sha256": 0, "install.sh": 0},
                    "v2.0": {"tar.gz": 53, "tar.gz.sha256": 0, "install.sh": 0},
                },
            )

    def test_summarize_assets_per_tag(self):
        rels = [
            {
                "tag_name": "v1.0",
                "published_at": "2026-12-01T00:00:00Z",
                "assets": [
                    {"name": "ward-darwin-arm64.tar.gz", "download_count": 30},
                    {"name": "ward-darwin-arm64.tar.gz.sha256", "download_count": 12},
                    {"name": "install.sh", "download_count": 15},
                    {"name": "notes.txt", "download_count": 99},
                ],
            },
            {
                "tag_name": "v2.0",
                "published_at": "2026-12-10T00:00:00Z",
                "assets": [
                    {"name": "ward-darwin-arm64.tar.gz", "download_count": 40},
                    {"name": "ward-darwin-arm64.tar.gz.sha256", "download_count": 20},
                ],
            },
        ]
        by_asset = self.mod.summarize_assets(rels)
        self.assertEqual(
            by_asset,
            {
                "v1.0": {"tar.gz": 30, "tar.gz.sha256": 12, "install.sh": 15},
                "v2.0": {"tar.gz": 40, "tar.gz.sha256": 20, "install.sh": 0},
            },
        )

    def test_channel_split_no_7d_history_reports_unmeasurable_with_start_ts(self):
        started = ago(3)
        cur_by_asset = {"v2.0": {"tar.gz": 60, "tar.gz.sha256": 20, "install.sh": 22}}
        asset_snaps = [
            (started, "v2.0", {"v2.0": {"tar.gz": 40, "tar.gz.sha256": 10, "install.sh": 11}}),
            (NOW, "v2.0", cur_by_asset),
        ]
        split = self.mod.compute_channel_split(NOW, cur_by_asset, asset_snaps, [])
        self.assertFalse(split["measurable"])
        self.assertEqual(split["started_at"], started)
        line = self.mod.format_channel_split(split)
        self.assertIn("못 잼", line)
        self.assertIn(started.isoformat(), line)
        self.assertNotIn("설치 스크립트=0", line)

    def test_channel_split_normal_and_third_col_self_excluded(self):
        base_by_asset = {
            "v1.0": {"tar.gz": 50, "tar.gz.sha256": 10, "install.sh": 12},
            "v2.0": {"tar.gz": 50, "tar.gz.sha256": 10, "install.sh": 12},
        }
        cur_by_asset = {
            "v1.0": {"tar.gz": 50, "tar.gz.sha256": 10, "install.sh": 12},
            "v2.0": {"tar.gz": 110, "tar.gz.sha256": 35, "install.sh": 40},
        }
        asset_snaps = [
            (ago(7), "v2.0", base_by_asset),
            (NOW, "v2.0", cur_by_asset),
        ]
        self_text = "\n".join([
            f"{ago(10).isoformat()}\t1",               # outside 7d window
            f"{ago(3).isoformat()}\t1",                # install.sh self run #1
            f"{ago(2).isoformat()}\t1",                # install.sh self run #2
            f"{ago(1).isoformat()}\t1\tbot",           # 3rd col: bot/manual -> NOT subtracted from install path
            f"{ago(1).isoformat()}\t1\tmanual-check",  # 3rd col: bot/manual -> NOT subtracted from install path
            f"{NOW.isoformat()}\t1\t",                 # empty 3rd col -> install.sh self run #3
        ])
        self_entries = self.mod.parse_self_entries(self_text)
        split = self.mod.compute_channel_split(NOW, cur_by_asset, asset_snaps, self_entries)
        self.assertTrue(split["measurable"])
        self.assertFalse(split["self_exceeds_sha256"])
        # tar.gz +60, sha256 +25, install.sh +28; own_install=3 (excluding 2 third-col lines)
        self.assertEqual(split["tarball_delta"], 60)
        self.assertEqual(split["sha256_delta"], 25)
        self.assertEqual(split["install_sh_delta"], 28)
        self.assertEqual(split["own_install"], 3)
        self.assertEqual(split["install_path"], 22)
        self.assertEqual(split["other_path"], 35)

        line = self.mod.format_channel_split(split)
        self.assertEqual(len(line.splitlines()), 1)
        self.assertIn("설치 스크립트=22", line)
        self.assertIn("나머지(본체만 받음: brew·mise·로봇)=35", line)

    def test_channel_split_self_exceeds_sha256_clamps_to_zero_with_note(self):
        base_by_asset = {"v2.0": {"tar.gz": 50, "tar.gz.sha256": 10, "install.sh": 10}}
        cur_by_asset = {"v2.0": {"tar.gz": 60, "tar.gz.sha256": 12, "install.sh": 12}}
        asset_snaps = [(ago(7), "v2.0", base_by_asset), (NOW, "v2.0", cur_by_asset)]
        self_entries = [(ago(5), False), (ago(4), False), (ago(3), False), (ago(2), False), (ago(1), False)]
        split = self.mod.compute_channel_split(NOW, cur_by_asset, asset_snaps, self_entries)
        self.assertTrue(split["measurable"])
        self.assertTrue(split["self_exceeds_sha256"])
        self.assertEqual(split["install_path"], 0)
        self.assertEqual(split["other_path"], 8)
        line = self.mod.format_channel_split(split)
        self.assertIn("설치 스크립트=0", line)
        self.assertIn("우리 것이 더 많음", line)
        self.assertNotIn("=-", line)

    def test_corrupted_asset_and_self_lines_skipped(self):
        asset_text = "\n".join([
            "not-a-valid-line",
            f"{ago(7).isoformat()}\tv2.0\t{{\"v2.0\": {{\"tar.gz\": 10, \"tar.gz.sha256\": 4, \"install.sh\": 5}}}}",
            "2026-12-20T00:00:00\tv2.0\t{\"v2.0\": {\"tar.gz\": 99}}",   # naive ts
            f"{ago(4).isoformat()}\tv2.0\t{{bad json",
            f"{ago(3).isoformat()}\tv2.0\t[1, 2, 3]",
            f"{ago(2).isoformat()}\tv2.0\t{{\"v2.0\": 123}}",            # counts not dict
            f"{ago(1).isoformat()}\tv2.0\t{{\"v2.0\": {{\"tar.gz\": true}}}}",  # bool count
            f"{NOW.isoformat()}\tv2.0\t{{\"v2.0\": {{\"tar.gz\": 25, \"tar.gz.sha256\": 10, \"install.sh\": 11}}}}",
        ])
        parsed_assets = self.mod.parse_asset_snapshots(asset_text)
        self.assertEqual(len(parsed_assets), 2)

        self_text = "\n".join([
            "",
            "broken-line",
            "2026-12-24T00:00:00\t1",              # naive ts
            f"{ago(4).isoformat()}\t1",            # legacy 2-col install self
            f"{ago(3).isoformat()}\t1\tinstall.sh",  # explicit install.sh self
            f"{ago(2).isoformat()}\t1\tbrew",      # explicit brew self
            f"{ago(1).isoformat()}\t1\tmanual",    # other 3rd-col self
        ])
        parsed_self = self.mod.parse_self_entries(self_text)
        self.assertEqual(
            parsed_self,
            [(ago(4), ""), (ago(3), "install.sh"), (ago(2), "brew"), (ago(1), "manual")],
        )

    def test_main_stdout_json_unchanged_and_stderr_channel_line(self):
        rels = [
            {
                "tag_name": "v2.0", "draft": False, "prerelease": False,
                "published_at": "2026-12-10T00:00:00Z",
                "assets": [
                    {"name": "ward-darwin-arm64.tar.gz", "download_count": 110},
                    {"name": "ward-darwin-arm64.tar.gz.sha256", "download_count": 35},
                    {"name": "install.sh", "download_count": 40},
                ],
            },
            {
                "tag_name": "v1.0", "draft": False, "prerelease": False,
                "published_at": "2026-12-01T00:00:00Z",
                "assets": [
                    {"name": "ward-darwin-arm64.tar.gz", "download_count": 50},
                    {"name": "ward-darwin-arm64.tar.gz.sha256", "download_count": 10},
                    {"name": "install.sh", "download_count": 12},
                ],
            },
        ]
        with tempfile.TemporaryDirectory() as d:
            base = pathlib.Path(d)
            state = base / "downloads.tsv"
            self_tsv = base / "self.tsv"
            by_tag = base / "downloads-by-tag.tsv"
            by_asset = base / "downloads-by-asset.tsv"

            state.write_text(f"{ago(14).isoformat()}\t80\n{ago(7).isoformat()}\t100\n")
            by_tag.write_text(f"{ago(7).isoformat()}\tv2.0\t{{\"v1.0\": 50, \"v2.0\": 50}}\n")
            by_asset.write_text(
                "corrupted-asset-line\n"
                + f"{ago(7).isoformat()}\tv2.0\t"
                + json.dumps(
                    {
                        "v1.0": {"tar.gz": 50, "tar.gz.sha256": 10, "install.sh": 12},
                        "v2.0": {"tar.gz": 50, "tar.gz.sha256": 10, "install.sh": 12},
                    },
                    sort_keys=True,
                )
                + "\n"
            )
            self_tsv.write_text(
                "\n".join([
                    "corrupted-self-line",
                    f"{ago(10).isoformat()}\t1",         # prev window own (1)
                    f"{ago(2).isoformat()}\t1",          # cur window install self (1)
                    f"{ago(1).isoformat()}\t1\tbot",     # cur window 3rd-col (counts in users, excluded from install path)
                ]) + "\n"
            )

            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.mod.main(state, self_tsv, by_tag, fetch_releases=lambda: rels, now=NOW, by_asset_path=by_asset)

            # ① stdout JSON shape and users cur/prev values strictly fixed
            raw_stdout = out.getvalue().strip()
            expected_json = json.dumps({"asof": NOW.isoformat(), "values": {"users": {"cur": 58, "prev": 19}}})
            self.assertEqual(raw_stdout, expected_json)

            # stderr has 1 line for crawl + 1 line for 7-day channel split + 1 line for 7-day breakdown
            err_lines = err.getvalue().strip().splitlines()
            self.assertEqual(len(err_lines), 3)
            self.assertEqual(err_lines[0], "old-release crawl subtracted: cur=0 prev=0")
            # tar.gz +60, sha256 +25, own_install=1 (bot line excluded) -> install=24, other=35
            self.assertIn("설치 스크립트=24", err_lines[1])
            self.assertIn("나머지(본체만 받음: brew·mise·로봇)=35", err_lines[1])
            self.assertIn("우리 확인용 제외=2 (install=1, brew=0, 기타=1)", err_lines[2])
            self.assertIn("구판 크롤 제외=0", err_lines[2])
            self.assertIn("기존 손님 재다운로드 추정(다중 릴리스 최대)=0", err_lines[2])

            # downloads-by-asset.tsv appended with current snapshot
            valid_snaps = self.mod.parse_asset_snapshots(by_asset.read_text())
            self.assertEqual(len(valid_snaps), 2)
            self.assertEqual(valid_snaps[1][0], NOW)
            self.assertEqual(valid_snaps[1][2]["v2.0"], {"tar.gz": 110, "tar.gz.sha256": 35, "install.sh": 40})

    def test_channel_split_subtracts_own_brew_from_other_path_and_install_sh_from_install_path(self):
        base_by_asset = {"v2.0": {"tar.gz": 100, "tar.gz.sha256": 20, "install.sh": 25}}
        cur_by_asset = {"v2.0": {"tar.gz": 160, "tar.gz.sha256": 45, "install.sh": 55}}
        asset_snaps = [(ago(7), "v2.0", base_by_asset), (NOW, "v2.0", cur_by_asset)]
        self_text = "\n".join([
            f"{ago(9).isoformat()}\t1\tbrew",        # outside 7d window
            f"{ago(5).isoformat()}\t1",              # legacy 2-col -> own_install #1
            f"{ago(4).isoformat()}\t1\tinstall.sh",  # explicit install.sh -> own_install #2
            f"{ago(3).isoformat()}\t1\tbrew",        # own_brew #1
            f"{ago(2).isoformat()}\t1\tbrew",        # own_brew #2
            f"{ago(1).isoformat()}\t1\tbrew",        # own_brew #3
            f"{ago(1).isoformat()}\t1\tbot",         # other -> neither install nor brew
        ])
        self_entries = self.mod.parse_self_entries(self_text)
        split = self.mod.compute_channel_split(NOW, cur_by_asset, asset_snaps, self_entries)
        self.assertTrue(split["measurable"])
        self.assertFalse(split["self_exceeds_sha256"])
        self.assertFalse(split["self_exceeds_other"])
        # tar.gz +60, sha256 +25 -> other_raw = 35; own_install=2 -> install_path=23; own_brew=3 -> other_path=32
        self.assertEqual(split["own_install"], 2)
        self.assertEqual(split["own_brew"], 3)
        self.assertEqual(split["install_path"], 23)
        self.assertEqual(split["other_raw"], 35)
        self.assertEqual(split["other_path"], 32)
        line = self.mod.format_channel_split(split)
        self.assertIn("설치 스크립트=23", line)
        self.assertIn("나머지(본체만 받음: brew·mise·로봇)=32", line)
        self.assertIn("우리 brew=3", line)

    def test_channel_split_own_brew_exceeds_other_clamps_to_zero(self):
        base_by_asset = {"v2.0": {"tar.gz": 50, "tar.gz.sha256": 10, "install.sh": 10}}
        cur_by_asset = {"v2.0": {"tar.gz": 62, "tar.gz.sha256": 20, "install.sh": 20}}
        asset_snaps = [(ago(7), "v2.0", base_by_asset), (NOW, "v2.0", cur_by_asset)]
        # tar.gz +12, sha256 +10 -> other_raw=2, own_brew=4 -> clamps to 0
        self_entries = [(ago(4), "brew"), (ago(3), "brew"), (ago(2), "brew"), (ago(1), "brew")]
        split = self.mod.compute_channel_split(NOW, cur_by_asset, asset_snaps, self_entries)
        self.assertTrue(split["self_exceeds_other"])
        self.assertEqual(split["other_raw"], 2)
        self.assertEqual(split["other_path"], 0)
        line = self.mod.format_channel_split(split)
        self.assertIn("나머지(본체만 받음: brew·mise·로봇)=0", line)
        self.assertIn("우리 brew가 더 많음", line)
        self.assertNotIn("=-", line)

    def test_window_breakdown_separates_old_crawl_and_multi_release_redownloads(self):
        tag_snaps = [
            (ago(7), "v0.1.70", {"v0.1.50": 10, "v0.1.70": 100}),
            (ago(5), "v0.1.71", {"v0.1.50": 30, "v0.1.70": 120, "v0.1.71": 35}),
            (NOW, "v0.1.72", {"v0.1.50": 50, "v0.1.70": 125, "v0.1.71": 35, "v0.1.72": 40}),
        ]
        # Snapshot 1->2: v0.1.50 +20 (crawl), v0.1.70 +20 (prev_latest -> active), v0.1.71 +35 (new -> active)
        # Snapshot 2->3: v0.1.50 +20 (crawl), v0.1.70 +5 (pre-existing non-latest -> crawl), v0.1.72 +40 (new -> active)
        breakdown = self.mod.compute_window_breakdown(tag_snaps, ago(7), NOW)
        self.assertTrue(breakdown["measurable"])
        self.assertEqual(breakdown["crawl"], 45)
        self.assertEqual(breakdown["active_by_tag"], {"v0.1.70": 20, "v0.1.71": 35, "v0.1.72": 40})
        self.assertEqual(breakdown["active_total"], 95)
        self.assertEqual(breakdown["tag_count"], 3)
        self.assertEqual(breakdown["max_single_tag"], 40)
        self.assertEqual(breakdown["redownload_estimate"], 55)

        own_7d = {"install": 2, "brew": 4, "other": 0, "total": 6}
        line = self.mod.format_7d_breakdown(own_7d, breakdown)
        self.assertIn("우리 확인용 제외=6 (install=2, brew=4)", line)
        self.assertIn("구판 크롤 제외=45", line)
        self.assertIn("기존 손님 재다운로드 추정(다중 릴리스 최대)=55", line)
        self.assertIn("v0.1.72=+40, v0.1.71=+35, v0.1.70=+20", line)

    def test_main_multi_release_and_brew_self_keeps_json_and_prints_breakdown(self):
        rels = [
            {
                "tag_name": "v0.1.72", "draft": False, "prerelease": False,
                "published_at": "2026-12-23T00:00:00Z",
                "assets": [
                    {"name": "ward-darwin-arm64.tar.gz", "download_count": 40},
                    {"name": "ward-darwin-arm64.tar.gz.sha256", "download_count": 15},
                    {"name": "install.sh", "download_count": 18},
                ],
            },
            {
                "tag_name": "v0.1.71", "draft": False, "prerelease": False,
                "published_at": "2026-12-20T00:00:00Z",
                "assets": [
                    {"name": "ward-darwin-arm64.tar.gz", "download_count": 35},
                    {"name": "ward-darwin-arm64.tar.gz.sha256", "download_count": 10},
                    {"name": "install.sh", "download_count": 12},
                ],
            },
            {
                "tag_name": "v0.1.70", "draft": False, "prerelease": False,
                "published_at": "2026-12-10T00:00:00Z",
                "assets": [
                    {"name": "ward-darwin-arm64.tar.gz", "download_count": 120},
                    {"name": "ward-darwin-arm64.tar.gz.sha256", "download_count": 30},
                    {"name": "install.sh", "download_count": 30},
                ],
            },
            {
                "tag_name": "v0.1.50", "draft": False, "prerelease": False,
                "published_at": "2026-12-01T00:00:00Z",
                "assets": [
                    {"name": "ward-darwin-arm64.tar.gz", "download_count": 50},
                    {"name": "ward-darwin-arm64.tar.gz.sha256", "download_count": 5},
                    {"name": "install.sh", "download_count": 5},
                ],
            },
        ]
        with tempfile.TemporaryDirectory() as d:
            base = pathlib.Path(d)
            state = base / "downloads.tsv"
            self_tsv = base / "self.tsv"
            by_tag = base / "downloads-by-tag.tsv"
            by_asset = base / "downloads-by-asset.tsv"

            # total at d14=90, d7=110 (v0.1.50=10 + v0.1.70=100), now=245 (+135 raw)
            state.write_text(f"{ago(14).isoformat()}\t90\n{ago(7).isoformat()}\t110\n")
            by_tag.write_text(
                f"{ago(7).isoformat()}\tv0.1.70\t"
                + json.dumps({"v0.1.50": 10, "v0.1.70": 100}, sort_keys=True)
                + "\n"
                + f"{ago(4).isoformat()}\tv0.1.71\t"
                + json.dumps({"v0.1.50": 30, "v0.1.70": 120, "v0.1.71": 35}, sort_keys=True)
                + "\n"
            )
            by_asset.write_text(
                f"{ago(7).isoformat()}\tv0.1.70\t"
                + json.dumps(
                    {
                        "v0.1.50": {"tar.gz": 10, "tar.gz.sha256": 5, "install.sh": 5},
                        "v0.1.70": {"tar.gz": 100, "tar.gz.sha256": 20, "install.sh": 20},
                    },
                    sort_keys=True,
                )
                + "\n"
            )
            self_tsv.write_text(
                "\n".join([
                    f"{ago(3).isoformat()}\t1\tinstall.sh",
                    f"{ago(2).isoformat()}\t1\tbrew",
                    f"{ago(1).isoformat()}\t1\tbrew",
                ]) + "\n"
            )

            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.mod.main(state, self_tsv, by_tag, fetch_releases=lambda: rels, now=NOW, by_asset_path=by_asset)

            # raw +135, own_cur=3, crawl_cur=40 (v0.1.50: 10->30->50) => cur=92, prev=20
            payload = json.loads(out.getvalue())
            self.assertEqual(payload, {"asof": NOW.isoformat(), "values": {"users": {"cur": 92, "prev": 20}}})

            err_lines = err.getvalue().strip().splitlines()
            self.assertEqual(len(err_lines), 3)
            self.assertEqual(err_lines[0], "old-release crawl subtracted: cur=40 prev=0")
            # tar.gz +135, sha256 +35 (60-25), own_install=1 => install_path=34
            # other_raw=100, own_brew=2 => other_path=98
            self.assertIn("설치 스크립트=34", err_lines[1])
            self.assertIn("나머지(본체만 받음: brew·mise·로봇)=98", err_lines[1])
            self.assertIn("우리 brew=2", err_lines[1])
            self.assertIn("우리 확인용 제외=3 (install=1, brew=2)", err_lines[2])
            self.assertIn("구판 크롤 제외=40", err_lines[2])
            self.assertIn("기존 손님 재다운로드 추정(다중 릴리스 최대)=55", err_lines[2])


if __name__ == "__main__":
    unittest.main()
