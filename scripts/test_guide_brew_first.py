#!/usr/bin/env python3
"""Offline regression test verifying Homebrew precedes curl across the 11 general macOS SEO guides.

Checks ward-0249 invariants:
- In all 11 general macOS SEO guide bodies (outside JSON-LD/FAQ),
  `brew install whereisdw/ward/ward` + `ward audit` appears before
  `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh`.
- Each guide states truthfully that Apple Silicon Macs only are supported for prebuilt
  installs, `brew` does not run an audit automatically, `curl` runs the first audit
  automatically, and links to `Inspect install.sh`.
- All 11 guides have zero horizontal overflow at 390x844 when headless Chrome is available.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import pathlib
import re
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
WALK = ROOT / "scripts" / "walk"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
BREW_CMD = "brew install whereisdw/ward/ward"
BREW_TWO_LINE = f"{BREW_CMD}\nward audit"
CURL_CMD = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
INSPECT_LINK = f'<a href="{REPO_URL}/blob/main/install.sh">Inspect install.sh</a>'

PACKAGE_MANAGER_SLUGS = (
    "homebrew-cli-json-audit",
    "linux-intel-mac-cargo-audit",
    "mise-aqua-ai-agent-audit",
)


def _discover_general_guide_slugs(docs_dir: pathlib.Path = DOCS_DIR) -> tuple[str, ...]:
    all_disk_slugs = {p.parent.name for p in docs_dir.glob("*/index.html") if p.is_file()}
    return tuple(sorted(all_disk_slugs - set(PACKAGE_MANAGER_SLUGS)))


def _load_walk_module():
    loader = importlib.machinery.SourceFileLoader("ward_walk_guide_brew_test", str(WALK))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _body_without_faq(doc_html: str) -> str:
    m_body = re.search(r"<body\b[^>]*>(.*?)</body>", doc_html, flags=re.DOTALL | re.IGNORECASE)
    if m_body is None:
        raise AssertionError("missing <body> in guide HTML")
    body = m_body.group(1)
    body = re.sub(r'<section\b[^>]*\bid="faq"[^>]*>.*?</section>', "", body, flags=re.DOTALL | re.IGNORECASE)
    return re.sub(r'<span class="flag">([^<]*)</span>', r"\1", body)


class GuideBrewFirstTests(unittest.TestCase):
    def test_target_eleven_guides_put_brew_before_curl_with_truthful_notes(self) -> None:
        all_disk_slugs = {p.parent.name for p in DOCS_DIR.glob("*/index.html")}
        self.assertTrue(
            set(PACKAGE_MANAGER_SLUGS).issubset(all_disk_slugs),
            msg="package manager guide slugs missing from docs/*/index.html",
        )
        general_slugs = _discover_general_guide_slugs()
        self.assertGreaterEqual(len(general_slugs), 11)
        self.assertEqual(
            set(general_slugs) | set(PACKAGE_MANAGER_SLUGS),
            all_disk_slugs,
            msg="guide slug partition out of sync with docs/*/index.html",
        )

        for slug in general_slugs:
            path = DOCS_DIR / slug / "index.html"
            self.assertTrue(path.is_file(), msg=f"missing guide page: {path}")
            raw_html = path.read_text(encoding="utf-8")
            body = _body_without_faq(raw_html)

            with self.subTest(slug=slug):
                self.assertIn(BREW_TWO_LINE, body, msg=f"{slug}: missing two-line Homebrew + ward audit box")
                self.assertIn(CURL_CMD, body, msg=f"{slug}: missing curl fallback command")
                self.assertIn(INSPECT_LINK, body, msg=f"{slug}: missing Inspect install.sh link")
                self.assertIn("Apple Silicon Macs only", body, msg=f"{slug}: missing Apple Silicon Macs only note")
                self.assertIn(
                    "<code>brew</code> does not run an audit for you",
                    body,
                    msg=f"{slug}: missing truthful note that brew does not auto-run audit",
                )
                self.assertIn(
                    "runs your first <code>ward audit</code> automatically",
                    body,
                    msg=f"{slug}: missing truthful note that curl auto-runs first audit",
                )

                brew_idx = body.index(BREW_CMD)
                curl_idx = body.index(CURL_CMD)
                self.assertLess(
                    brew_idx,
                    curl_idx,
                    msg=f"{slug}: brew install ({brew_idx}) must appear before curl install ({curl_idx})",
                )

                # Also verify the two-line brew box precedes the curl box in the full install section
                brew_box_idx = body.index(f"<pre><code>{BREW_TWO_LINE}</code></pre>")
                curl_box_idx = body.index(f"<pre><code>{CURL_CMD}</code></pre>")
                self.assertLess(
                    brew_box_idx,
                    curl_box_idx,
                    msg=f"{slug}: Homebrew .cmd-box must appear before curl .cmd-box",
                )

    def test_four_guides_put_brew_before_curl_in_faq_json_ld_and_meta(self) -> None:
        import html as html_lib

        faq_brew_first_cases = (
            ("claude-code-overnight-audit", 3),
            ("claude-code-plugin", 0),
            ("codex-audit", 2),
            ("raycast-ai-agent-audit", 0),
        )
        for slug, qa_index in faq_brew_first_cases:
            raw_html = (DOCS_DIR / slug / "index.html").read_text(encoding="utf-8")
            with self.subTest(slug=slug):
                json_ld_blocks = [
                    json.loads(m)
                    for m in re.findall(
                        r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
                        raw_html,
                        flags=re.DOTALL | re.IGNORECASE,
                    )
                ]
                faq_blocks = [b for b in json_ld_blocks if isinstance(b, dict) and b.get("@type") == "FAQPage"]
                self.assertEqual(len(faq_blocks), 1, msg=f"{slug}: expected 1 FAQPage block")
                ld_answer = faq_blocks[0]["mainEntity"][qa_index]["acceptedAnswer"]["text"]
                self.assertIn(BREW_CMD, ld_answer, msg=f"{slug}: FAQPage Q#{qa_index + 1} missing {BREW_CMD!r}")
                self.assertIn("curl", ld_answer, msg=f"{slug}: FAQPage Q#{qa_index + 1} missing curl")
                self.assertLess(
                    ld_answer.index(BREW_CMD),
                    ld_answer.index("curl"),
                    msg=f"{slug}: FAQPage Q#{qa_index + 1} must put {BREW_CMD!r} before curl",
                )

                faq_match = re.search(
                    r'<section\b[^>]*\bid=["\']faq["\'][^>]*>(.*?)</section>',
                    raw_html,
                    flags=re.DOTALL | re.IGNORECASE,
                )
                self.assertIsNotNone(faq_match, msg=f"{slug}: missing #faq section")
                assert faq_match is not None
                faq_plain = re.sub(
                    r"\s+",
                    " ",
                    html_lib.unescape(re.sub(r"<[^>]+>", "", faq_match.group(1))),
                ).strip()
                self.assertIn(ld_answer, faq_plain, msg=f"{slug}: visible #faq does not match JSON-LD FAQPage")

                if slug == "codex-audit":
                    meta_match = re.search(
                        r'<meta\s+name="description"\s+content="([^"]+)"',
                        raw_html,
                    )
                    self.assertIsNotNone(meta_match, msg="codex-audit: missing meta description")
                    assert meta_match is not None
                    meta_desc = meta_match.group(1)
                    self.assertLess(
                        meta_desc.index("Homebrew"),
                        meta_desc.index("curl"),
                        msg="codex-audit: meta description must put Homebrew before curl",
                    )
                    tech_articles = [
                        b for b in json_ld_blocks if isinstance(b, dict) and b.get("@type") == "TechArticle"
                    ]
                    self.assertEqual(len(tech_articles), 1, msg="codex-audit: expected 1 TechArticle block")
                    tech_desc = tech_articles[0]["description"]
                    self.assertLess(
                        tech_desc.index("Homebrew"),
                        tech_desc.index("curl"),
                        msg="codex-audit: TechArticle description must put Homebrew before curl",
                    )

    def _run_chrome_probe(
        self,
        browser: str,
        page: pathlib.Path,
        profile_root: pathlib.Path,
        slug: str,
        probe_id: str = "ward-guide-390-probe",
        timeout: float = 60.0,
    ) -> dict | None:
        pattern = re.compile(rf'<pre id="{re.escape(probe_id)}">([^<]+)</pre>')
        for attempt in range(2):
            profile_dir = profile_root / f"profile-{slug}-{attempt}"
            extra_flags = (
                ["--disable-gpu-compositing", "--disable-software-rasterizer"]
                if attempt > 0
                else []
            )
            cmd = [
                browser,
                "--headless=new",
                "--disable-gpu",
                *extra_flags,
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-sync",
                "--disable-component-update",
                "--metrics-recording-only",
                "--use-mock-keychain",
                "--password-store=basic",
                "--hide-scrollbars",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={profile_dir}",
                "--window-size=390,844",
                "--virtual-time-budget=2000",
                "--dump-dom",
                page.as_uri(),
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                raw_out = exc.stdout if exc.stdout is not None else exc.output
                if isinstance(raw_out, bytes):
                    partial_out = raw_out.decode("utf-8", errors="replace")
                else:
                    partial_out = raw_out or ""
                m = pattern.search(partial_out)
                if m is not None:
                    return json.loads(m.group(1))
                if attempt == 0:
                    continue
                self.fail(f"{slug}: Chrome probe {probe_id} timed out after {timeout:g}s on both attempts")
            m = pattern.search(proc.stdout or "")
            if m is not None:
                return json.loads(m.group(1))
            if proc.returncode != 0 and attempt == 0:
                continue
            stderr_text = proc.stderr or ""
            if proc.returncode < 0 and "CVDisplayLinkCreateWithCGDisplay failed" in stderr_text:
                return None
            self.assertEqual(proc.returncode, 0, msg=f"{slug}: {stderr_text}")
            self.fail(f"{slug}: probe {probe_id} missing from rendered DOM")
        self.fail(f"{slug}: Chrome probe {probe_id} failed without output")

    def test_chrome_probe_salvage_retry_and_failure_table(self) -> None:
        display_err = "CVDisplayLinkCreateWithCGDisplay failed. CVReturn: -6670"
        ok_html = '<html><body><pre id="ward-guide-390-probe">{"overflowX":false}</pre></body></html>'
        ok_bytes = ok_html.encode("utf-8")

        cases = (
            ("timeout_salvages_bytes", [subprocess.TimeoutExpired("c", 60, output=ok_bytes)], {"overflowX": False}, 1),
            ("timeout_salvages_str", [subprocess.TimeoutExpired("c", 60, output=ok_html)], {"overflowX": False}, 1),
            (
                "timeout_retry_succeeds",
                [
                    subprocess.TimeoutExpired("c", 60, output="<html>partial</html>"),
                    subprocess.CompletedProcess("c", 0, stdout=ok_html, stderr=""),
                ],
                {"overflowX": False},
                2,
            ),
            (
                "double_timeout_fails",
                [
                    subprocess.TimeoutExpired("c", 60, output=""),
                    subprocess.TimeoutExpired("c", 60, output=""),
                ],
                AssertionError,
                2,
            ),
            (
                "signal_crash_retry_succeeds",
                [
                    subprocess.CompletedProcess("c", -10, stdout="", stderr=display_err),
                    subprocess.CompletedProcess("c", 0, stdout=ok_html, stderr=""),
                ],
                {"overflowX": False},
                2,
            ),
            (
                "displayless_sigbus_returns_none",
                [
                    subprocess.CompletedProcess("c", -10, stdout="", stderr=display_err),
                    subprocess.CompletedProcess("c", -10, stdout="", stderr=display_err),
                ],
                None,
                2,
            ),
            (
                "nonzero_exit_fails",
                [
                    subprocess.CompletedProcess("c", 1, stdout="", stderr="bad flag"),
                    subprocess.CompletedProcess("c", 1, stdout="", stderr="bad flag"),
                ],
                AssertionError,
                2,
            ),
        )
        with tempfile.TemporaryDirectory(prefix="ward-guide-probe-unit-") as tmp:
            tmp_path = pathlib.Path(tmp)
            page = tmp_path / "demo.html"
            page.write_text("<!doctype html><html><body></body></html>", encoding="utf-8")
            for label, outcomes, expected, expected_calls in cases:
                with self.subTest(case=label):
                    calls: list[list[str]] = []

                    def fake_run(cmd, _outcomes=outcomes, _calls=calls, **_kwargs):
                        idx = len(_calls)
                        _calls.append(cmd)
                        outcome = _outcomes[idx]
                        if isinstance(outcome, BaseException):
                            raise outcome
                        return outcome

                    with mock.patch.object(subprocess, "run", side_effect=fake_run):
                        if expected is AssertionError:
                            with self.assertRaises(AssertionError):
                                self._run_chrome_probe("/fake/chrome", page, tmp_path, "demo")
                        else:
                            res = self._run_chrome_probe("/fake/chrome", page, tmp_path, "demo")
                            self.assertEqual(res, expected)
                    self.assertEqual(len(calls), expected_calls)
                    if expected_calls == 2:
                        self.assertIn("--disable-gpu-compositing", calls[1])

    def test_target_eleven_guides_have_zero_390px_horizontal_overflow(self) -> None:
        walk_mod = _load_walk_module()
        browser = walk_mod.find_browser()
        if not browser:
            self.skipTest("no usable headless Chrome/Chromium available for 390px overflow check")

        probe_script = (
            "<script>"
            "(function () {"
            "  var pre = document.createElement('pre');"
            "  pre.id = 'ward-guide-390-probe';"
            "  pre.textContent = JSON.stringify({"
            "    overflowX: document.documentElement.scrollWidth > window.innerWidth,"
            "    scrollWidth: document.documentElement.scrollWidth,"
            "    innerWidth: window.innerWidth"
            "  });"
            "  document.body.appendChild(pre);"
            "})();"
            "</script>"
        )

        with tempfile.TemporaryDirectory(prefix="ward-guide-390-") as tmp:
            tmp_path = pathlib.Path(tmp)
            for slug in _discover_general_guide_slugs():
                raw_html = (DOCS_DIR / slug / "index.html").read_text(encoding="utf-8")
                page = tmp_path / f"{slug}.html"
                page.write_text(raw_html.replace("</body>", f"{probe_script}</body>"), encoding="utf-8")
                metrics = self._run_chrome_probe(browser, page, tmp_path, slug)
                if metrics is None:
                    self.skipTest("no usable headless Chrome/Chromium available for 390px overflow check")
                with self.subTest(slug=slug):
                    self.assertFalse(
                        metrics["overflowX"],
                        msg=f"{slug}: horizontal overflow at 390x844: {metrics}",
                    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
