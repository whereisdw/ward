#!/usr/bin/env python3
"""Offline tests validating the static GitHub Pages landing page docs/index.html."""
from html.parser import HTMLParser
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
LANDING_HTML = ROOT / "docs" / "index.html"
OG_CARD_SVG = ROOT / "docs" / "og-card.svg"
OG_CARD_PNG = ROOT / "docs" / "og-card.png"
ROBOTS_TXT = ROOT / "docs" / "robots.txt"
SITEMAP_XML = ROOT / "docs" / "sitemap.xml"
FAVICON_SVG = ROOT / "docs" / "favicon.svg"
LLMS_TXT = ROOT / "docs" / "llms.txt"
WALK = ROOT / "scripts" / "walk"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
RAYCAST_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"
CRATES_URL = f"{SCHEME}crates.io/crates/ward-audit"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
LLMS_URL = f"{PAGES_URL}llms.txt"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
ONE_LINE_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
GUIDE_SLUGS = (
    "claude-code-audit",
    "codex-audit",
    "ai-agent-secret-leak-check",
    "claude-code-plugin",
    "daily-ai-agent-audit",
    "ai-agent-command-network-audit",
    "raycast-ai-agent-audit",
    "homebrew-cli-json-audit",
    "ai-agent-privacy-read-only-audit",
    "linux-intel-mac-cargo-audit",
)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CHROME_PROBE_TIMEOUT = 60


def _load_walk_module():
    loader = importlib.machinery.SourceFileLoader("ward_walk_landing_test", str(WALK))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class LandingPageTests(unittest.TestCase):
    def test_landing_page_exists_and_has_no_external_blocking_assets(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        self.assertTrue(html.lstrip().lower().startswith("<!doctype html>"))
        self.assertNotRegex(html, r'<script[^>]+src=["\']https?://', msg="external script not allowed")
        self.assertNotRegex(
            html,
            r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://',
            msg="external stylesheet not allowed",
        )

    def test_landing_page_contains_value_prop_install_and_sample_output(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")

        # Must satisfy scripts/walk landing checks verbatim
        self.assertIn("See what your AI coding agents already did", html)
        self.assertIn(ONE_LINE_INSTALL, html)
        self.assertIn(BREW_INSTALL, html)
        self.assertIn(REPO_URL, html)

        # Core product identity, why it's good, and sample output
        self.assertRegex(html, r'<h1[^>]*id=["\']hero-title["\'][^>]*>.*ward.*</h1>')
        self.assertIn("Claude Code", html)
        self.assertIn("Codex", html)
        self.assertIn("Read-only", html)
        self.assertIn("Nothing left this Mac", html)
        self.assertIn("[masked]", html)
        self.assertIn("ward audit", html)
        self.assertIn("secret file", html)
        self.assertIn("destructive", html)

    def test_hero_key_elements_fit_above_1280x900_fold(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        required_ids = ("hero-title", "hero-value", "hero-install", "hero-benefits", "hero-sample")
        for elem_id in required_ids:
            self.assertIn(f'id="{elem_id}"', html, msg=f"missing required hero element id={elem_id}")

        probe_script = (
            "<script>"
            "(function () {"
            "const ids = ['hero-title','hero-value','hero-install','hero-benefits','hero-sample'];"
            "const out = {};"
            "for (const id of ids) {"
            "  const el = document.getElementById(id);"
            "  const r = el ? el.getBoundingClientRect() : null;"
            "  out[id] = r ? {top: Math.round(r.top), bottom: Math.round(r.bottom), right: Math.round(r.right), width: Math.round(r.width), height: Math.round(r.height), scrollWidth: Math.ceil(el.scrollWidth), clientWidth: Math.floor(el.clientWidth)} : null;"
            "}"
            "const samplePre = document.querySelector('#hero-sample pre');"
            "out._samplePre = samplePre ? {scrollWidth: Math.ceil(samplePre.scrollWidth), clientWidth: Math.floor(samplePre.clientWidth)} : null;"
            "const installCmd = document.getElementById('install-cmd');"
            "out._installCmd = installCmd ? {scrollWidth: Math.ceil(installCmd.scrollWidth), clientWidth: Math.floor(installCmd.clientWidth), text: installCmd.textContent.trim()} : null;"
            "out._overflowX = document.documentElement.scrollWidth > window.innerWidth;"
            "const pre = document.createElement('pre');"
            "pre.id = 'ward-layout-probe';"
            "pre.textContent = JSON.stringify(out);"
            "document.body.appendChild(pre);"
            "})();"
            "</script>"
        )
        metrics = self._run_chrome_probe(html, probe_script, "ward-layout-probe", "1280,900")
        if metrics is None:
            self.skipTest("no usable headless Chrome/Chromium available for viewport geometry check")
        self.assertFalse(metrics.get("_overflowX"), msg=f"horizontal overflow at 1280x900: {metrics}")
        for elem_id in required_ids:
            box = metrics.get(elem_id)
            self.assertIsNotNone(box, msg=f"element {elem_id} not found in DOM")
            self.assertGreater(box["width"], 0, msg=f"{elem_id} has zero width: {box}")
            self.assertGreater(box["height"], 0, msg=f"{elem_id} has zero height: {box}")
            self.assertGreaterEqual(box["top"], 0, msg=f"{elem_id} starts above viewport: {box}")
            self.assertLessEqual(box["bottom"], 900, msg=f"{elem_id} pushed below 900px fold: {box}")
            self.assertLessEqual(box["right"], 1280, msg=f"{elem_id} overflows 1280px width: {box}")
            self.assertLessEqual(
                box["scrollWidth"],
                box["clientWidth"],
                msg=f"{elem_id} horizontally clipped at 1280x900: {box}",
            )
        sample_pre = metrics.get("_samplePre")
        self.assertIsNotNone(sample_pre, msg="#hero-sample pre missing in DOM")
        self.assertLessEqual(
            sample_pre["scrollWidth"],
            sample_pre["clientWidth"],
            msg=f"#hero-sample pre horizontally clipped at 1280x900: {sample_pre}",
        )
        install_cmd = metrics.get("_installCmd")
        self.assertIsNotNone(install_cmd, msg="#install-cmd missing in DOM")
        self.assertLessEqual(
            install_cmd["scrollWidth"],
            install_cmd["clientWidth"],
            msg=f"#install-cmd horizontally clipped at 1280x900: {install_cmd}",
        )
        self.assertEqual(
            install_cmd.get("text"),
            f"{BREW_INSTALL}\nward audit",
            msg=f"#install-cmd must copy two-line Homebrew + ward audit command: {install_cmd}",
        )

    def test_walk_landing_step_passes_on_docs_index_html(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        with tempfile.TemporaryDirectory(prefix="ward-landing-walk-") as tmp:
            tmp_path = pathlib.Path(tmp)
            shot_dir = tmp_path / "shots"
            fake_browser = tmp_path / "fake-chrome"
            fake_browser.write_text(
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "for arg in sys.argv[1:]:\n"
                "    if arg.startswith('--screenshot='):\n"
                "        pathlib.Path(arg.split('=', 1)[1]).write_bytes("
                f"{PNG_MAGIC!r} + b'\\x00\\x00\\x00\\rIHDR')\n",
                encoding="utf-8",
            )
            fake_browser.chmod(0o755)

            env = dict(os.environ)
            env["WARD_WALK_REPO_URL"] = LANDING_HTML.as_uri()
            env["WARD_WALK_LANDING_ONLY"] = "1"
            env["WARD_WALK_BROWSER"] = str(fake_browser)
            env["WARD_WALK_SHOT_DIR"] = str(shot_dir)

            res = subprocess.run(
                [sys.executable, str(WALK)],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout}\nstderr={res.stderr}")
            self.assertRegex(res.stdout, r"^OK\tlanding\t\d+ms\ttouches=1\t.*value prop \+ install command visible")

    def test_landing_page_has_opengraph_twitter_meta_and_share_copy_controls(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")

        # OpenGraph & Twitter Card metadata for external channel link previews
        self.assertIn(f'<link rel="canonical" href="{PAGES_URL}">', html)
        self.assertNotIn(f'<link rel="canonical" href="{REPO_URL}', html)
        self.assertIn('<meta property="og:type" content="website">', html)
        self.assertIn('<meta property="og:site_name" content="ward">', html)
        self.assertRegex(html, r'<meta property="og:title" content="[^"]*ward[^"]*">')
        self.assertRegex(html, r'<meta property="og:description" content="[^"]*Claude Code[^"]*">')
        self.assertIn(f'<meta property="og:url" content="{PAGES_URL}">', html)
        self.assertNotIn(f'<meta property="og:url" content="{REPO_URL}', html)
        self.assertIn(f'<meta property="og:image" content="{OG_IMAGE_URL}">', html)
        self.assertIn('<meta property="og:image:type" content="image/png">', html)
        self.assertIn('<meta property="og:image:width" content="1200">', html)
        self.assertIn('<meta property="og:image:height" content="630">', html)
        self.assertRegex(html, r'<meta property="og:image:alt" content="[^"]*ward[^"]*">')
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', html)
        self.assertRegex(html, r'<meta name="twitter:title" content="[^"]*ward[^"]*">')
        self.assertRegex(html, r'<meta name="twitter:description" content="[^"]*Claude Code[^"]*">')
        self.assertIn(f'<meta name="twitter:image" content="{OG_IMAGE_URL}">', html)
        self.assertRegex(html, r'<meta name="twitter:image:alt" content="[^"]*ward[^"]*">')

        # One-click copy controls for install command and shareable one-liner
        self.assertIn('id="copy-btn"', html)
        self.assertIn('data-copy-target="install-cmd"', html)
        self.assertIn('id="copy-share-btn"', html)
        self.assertIn('data-copy-text="', html)
        self.assertIn('id="copy-share-cmd-btn"', html)
        self.assertIn('data-copy-target="share-cmd"', html)
        self.assertIn("navigator.clipboard", html)

    def test_alt_install_commands_have_one_click_copy_buttons(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        self.assertIn(f'<code id="install-cmd" class="install-cmd">{BREW_INSTALL}\nward audit</code>', html)
        expected = [
            ("curl-cmd", "copy-curl-btn", ONE_LINE_INSTALL),
            ("cargo-cmd", "copy-cargo-btn", f"cargo install --git {REPO_URL}"),
            ("plugin-marketplace-cmd", "copy-plugin-marketplace-btn", "/plugin marketplace add whereisdw/ward"),
            ("plugin-cmd", "copy-plugin-btn", "/plugin install ward@ward"),
        ]
        for code_id, btn_id, cmd in expected:
            with self.subTest(code_id=code_id):
                self.assertIn(f'<code id="{code_id}">{cmd}</code>', html)
                self.assertRegex(
                    html,
                    rf'<button\b[^>]*\bid="{btn_id}"[^>]*\bdata-copy-target="{code_id}"[^>]*>Copy</button>',
                )
        for doc_path in (LANDING_HTML, LLMS_TXT):
            self.assertTrue(doc_path.is_file(), msg=f"missing public doc: {doc_path}")
            self.assertNotIn(
                "cargo install ward-audit",
                doc_path.read_text(encoding="utf-8"),
                msg=f"ward-0084: {doc_path.name} must guide other platforms to cargo install --git, not cargo install ward-audit",
            )
        self.assertLess(
            html.index("/plugin marketplace add whereisdw/ward"),
            html.index("/plugin install ward@ward"),
            msg="marketplace add command must appear before plugin install command",
        )

    def test_og_card_svg_exists_valid_xml_1200x630_and_safe(self) -> None:
        self.assertTrue(OG_CARD_SVG.is_file(), msg=f"missing social card SVG: {OG_CARD_SVG}")
        svg_text = OG_CARD_SVG.read_text(encoding="utf-8")
        root = ET.fromstring(svg_text)
        self.assertTrue(root.tag.endswith("svg"), msg=f"unexpected root tag: {root.tag}")
        self.assertEqual(root.attrib.get("width"), "1200")
        self.assertEqual(root.attrib.get("height"), "630")
        self.assertEqual(root.attrib.get("viewBox"), "0 0 1200 630")
        for expected in ("ward", "Claude Code", "Codex", "Read-only", "[masked]", "github.com/whereisdw/ward"):
            self.assertIn(expected, svg_text)
        self.assertNotIn("<image", svg_text.lower())
        self.assertNotIn("@import", svg_text.lower())
        for forbidden in ("sk-ant-", "AKIA", "ghp_"):
            self.assertNotIn(forbidden, svg_text)

    def test_og_card_png_exists_valid_png_1200x630(self) -> None:
        self.assertTrue(OG_CARD_PNG.is_file(), msg=f"missing social card PNG: {OG_CARD_PNG}")
        data = OG_CARD_PNG.read_bytes()
        self.assertTrue(data.startswith(PNG_MAGIC), msg="og-card.png does not have PNG signature")
        self.assertGreaterEqual(len(data), 5000, msg=f"og-card.png unexpectedly small: {len(data)} bytes")
        self.assertEqual(data[12:16], b"IHDR", msg="og-card.png missing IHDR chunk")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (1200, 630), msg=f"unexpected PNG size: {width}x{height}")


    def test_seo_assets_robots_sitemap_and_favicon(self) -> None:
        html = LANDING_HTML.read_text(encoding="utf-8")
        self.assertIn('<link rel="icon" type="image/svg+xml" href="favicon.svg">', html)

        self.assertTrue(ROBOTS_TXT.is_file(), msg=f"missing robots.txt: {ROBOTS_TXT}")
        robots = ROBOTS_TXT.read_text(encoding="utf-8")
        self.assertIn("User-agent: *", robots)
        self.assertIn("Allow: /", robots)
        self.assertIn(f"Sitemap: {PAGES_URL}sitemap.xml", robots)

        self.assertTrue(SITEMAP_XML.is_file(), msg=f"missing sitemap.xml: {SITEMAP_XML}")
        sitemap_root = ET.fromstring(SITEMAP_XML.read_text(encoding="utf-8"))
        self.assertTrue(sitemap_root.tag.endswith("urlset"), msg=f"unexpected sitemap root: {sitemap_root.tag}")
        locs = [el.text.strip() for el in sitemap_root.iter() if el.tag.endswith("loc") and el.text]
        self.assertIn(PAGES_URL, locs)

        self.assertTrue(FAVICON_SVG.is_file(), msg=f"missing favicon.svg: {FAVICON_SVG}")
        fav_root = ET.fromstring(FAVICON_SVG.read_text(encoding="utf-8"))
        self.assertTrue(fav_root.tag.endswith("svg"), msg=f"unexpected favicon root: {fav_root.tag}")
        self.assertTrue(fav_root.attrib.get("viewBox"), msg="favicon.svg missing viewBox")

    def test_landing_page_has_valid_software_application_json_ld(self) -> None:
        html = LANDING_HTML.read_text(encoding="utf-8")
        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        self.assertGreaterEqual(len(blocks), 1, msg="missing application/ld+json script block")
        data = json.loads(blocks[0])
        self.assertEqual(data.get("@context"), f"{SCHEME}schema.org")
        self.assertEqual(data.get("@type"), "SoftwareApplication")
        self.assertEqual(data.get("name"), "ward")
        self.assertEqual(data.get("applicationCategory"), "DeveloperApplication")
        self.assertEqual(data.get("operatingSystem"), "macOS")
        self.assertEqual(data.get("url"), PAGES_URL)
        self.assertEqual(data.get("codeRepository"), REPO_URL)
        self.assertEqual(data.get("releaseNotes"), f"{REPO_URL}/releases/latest")
        software_help = data.get("softwareHelp")
        self.assertIsInstance(software_help, dict, msg=f"missing softwareHelp object: {data}")
        self.assertEqual(software_help.get("@type"), "CreativeWork")
        self.assertEqual(software_help.get("url"), f"{REPO_URL}#readme")
        same_as = data.get("sameAs")
        self.assertIsInstance(same_as, list, msg=f"missing sameAs array: {data}")
        for expected_entity in (REPO_URL, CRATES_URL, RAYCAST_STORE_URL, RAYCAST_URL):
            self.assertIn(expected_entity, same_as, msg=f"sameAs missing {expected_entity!r}")
        self.assertLess(
            same_as.index(RAYCAST_STORE_URL),
            same_as.index(RAYCAST_URL),
            msg="sameAs should list the official Raycast Store URL before the source repo",
        )
        self.assertEqual(data.get("image"), OG_IMAGE_URL)
        self.assertEqual(data.get("license"), f"{REPO_URL}/blob/main/LICENSE")
        features = data.get("featureList")
        self.assertIsInstance(features, list, msg=f"missing featureList array: {data}")
        self.assertGreaterEqual(len(features), 4)
        joined_features = " ".join(features)
        for expected in ("Read-only", "[masked]", "--since-last", "--share --markdown"):
            self.assertIn(expected, joined_features, msg=f"featureList missing {expected!r}")
        self.assertIn("Claude Code", data.get("description", ""))
        offers = data.get("offers")
        self.assertIsInstance(offers, dict, msg=f"missing offers object: {data}")
        self.assertEqual(offers.get("@type"), "Offer")
        self.assertEqual(str(offers.get("price")), "0")
        self.assertEqual(offers.get("priceCurrency"), "USD")

    def test_landing_page_includes_raycast_extension_link(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        self.assertIn("Raycast extension", html)
        details_match = re.search(
            r'<details\b[^>]*\bid="other-install-methods"[^>]*>(.*?)</details>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(details_match, msg="missing #other-install-methods <details>")
        assert details_match is not None
        details_html = details_match.group(1)
        store_href = f'href="{RAYCAST_STORE_URL}"'
        repo_href = f'href="{RAYCAST_URL}"'
        self.assertIn(store_href, details_html, msg="#other-install-methods missing official Raycast Store link")
        self.assertIn(repo_href, details_html, msg="#other-install-methods missing whereisdw/raycast-ward source link")
        self.assertIn(
            '<code id="raycast-cmd">gh repo clone whereisdw/raycast-ward &amp;&amp; cd raycast-ward &amp;&amp; npm install &amp;&amp; npm run dev</code>',
            details_html,
        )
        self.assertLess(
            details_html.index(store_href),
            details_html.index(repo_href),
            msg="#other-install-methods must list the official Raycast Store link before the source repo",
        )
        self.assertLess(
            details_html.index(store_href),
            details_html.index('id="raycast-cmd"'),
            msg="#other-install-methods must list the official Raycast Store link before the dev clone command",
        )
        self.assertRegex(
            details_html,
            r'<button\b[^>]*\bid="copy-raycast-btn"[^>]*\bdata-copy-target="raycast-cmd"[^>]*>Copy</button>',
        )

    def test_landing_page_raycast_item_states_ward_cli_prerequisite_before_store_link(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        details_match = re.search(
            r'<details\b[^>]*\bid="other-install-methods"[^>]*>(.*?)</details>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(details_match, msg="missing #other-install-methods <details>")
        assert details_match is not None
        details_html = details_match.group(1)
        raycast_marker = "<strong>Raycast extension</strong>"
        self.assertIn(raycast_marker, details_html, msg="#other-install-methods missing Raycast extension item")
        raycast_item = details_html.split(raycast_marker, 1)[1].split("</div>", 1)[0]
        store_href = f'href="{RAYCAST_STORE_URL}"'
        self.assertIn("ward CLI", raycast_item, msg="Raycast item in #other-install-methods must mention ward CLI")
        self.assertIn(BREW_INSTALL, raycast_item, msg="Raycast item in #other-install-methods must include brew install whereisdw/ward/ward")
        self.assertIn(store_href, raycast_item, msg="Raycast item in #other-install-methods missing Raycast Store link")
        self.assertLess(
            raycast_item.index("ward CLI"),
            raycast_item.index(store_href),
            msg="Raycast item must state ward CLI prerequisite before the Raycast Store link",
        )
        self.assertLess(
            raycast_item.index(BREW_INSTALL),
            raycast_item.index(store_href),
            msg="Raycast item must show brew install whereisdw/ward/ward before the Raycast Store link",
        )
        for token in ("mise", "Cargo", "symlink", "~/.local/bin/ward", "~/.cargo/bin/ward"):
            self.assertIn(
                token,
                raycast_item,
                msg=f"Raycast item in #other-install-methods must mention {token!r}",
            )
        self.assertLess(
            raycast_item.index("~/.local/bin/ward"),
            raycast_item.index(store_href),
            msg="Raycast item must state ~/.local/bin/ward symlink guidance before the Raycast Store link",
        )
        self.assertLess(
            raycast_item.index("~/.cargo/bin/ward"),
            raycast_item.index(store_href),
            msg="Raycast item must state Cargo ~/.cargo/bin/ward auto-detection before the Raycast Store link",
        )
        before_store_plain = " ".join(re.sub(r"<[^>]+>", "", raycast_item.split(store_href, 1)[0]).split())
        self.assertRegex(
            before_store_plain.lower(),
            r"~/\.cargo/bin/ward[^;.)]*(?:detected automatically|auto-detected)",
            msg=f"Raycast item must state Cargo at ~/.cargo/bin/ward is detected automatically: {before_store_plain!r}",
        )
        self.assertNotRegex(
            before_store_plain.lower(),
            r"\bmise\s+or\s+cargo\b|\bcargo\s+or\s+mise\b|\bcargo\b[^;.)]*\bsymlink\b",
            msg=f"Raycast item must limit ~/.local/bin/ward symlink guidance to mise only: {before_store_plain!r}",
        )
        self.assertNotIn(
            "Raycast is macOS-only",
            raycast_item,
            msg="Raycast has Windows support; only the ward Raycast extension is macOS-only",
        )

    def test_landing_page_includes_codex_plugin_install_more_item(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        details_match = re.search(
            r'<details\b[^>]*\bid="other-install-methods"[^>]*>(.*?)</details>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(details_match, msg="missing #other-install-methods <details>")
        assert details_match is not None
        details_html = details_match.group(1)

        codex_marker = "<strong>Codex plugin</strong>"
        self.assertIn(codex_marker, details_html, msg="#other-install-methods missing Codex plugin item")
        codex_item = details_html.split(codex_marker, 1)[1].split("</div>", 1)[0]

        for expected in (
            "local <code>ward</code> CLI",
            ".codex-plugin/plugin.json",
            "name=ward-audit",
            "skills=./skills/",
            'href="codex-audit/"',
        ):
            self.assertIn(
                expected,
                codex_item,
                msg=f"Codex plugin item in #other-install-methods missing {expected!r}",
            )
        self.assertLess(
            codex_item.index("local <code>ward</code> CLI"),
            codex_item.index(".codex-plugin/plugin.json"),
            msg="Codex plugin item must state local ward CLI prerequisite before .codex-plugin/plugin.json",
        )
        self.assertTrue(
            (ROOT / "docs" / "codex-audit" / "index.html").is_file(),
            msg="missing docs/codex-audit/index.html target for Codex plugin link",
        )

    def test_install_more_line_flex_containers_have_no_bare_direct_text_nodes(self) -> None:
        void_tags = frozenset({
            "area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr",
        })

        def find_bare_flex_text_nodes(doc_html: str) -> list[str]:
            violations: list[str] = []

            class _FlexLineParser(HTMLParser):
                def __init__(self) -> None:
                    super().__init__()
                    self.stack: list[tuple[str, bool]] = []

                def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
                    tag_l = tag.lower()
                    if tag_l in void_tags:
                        return
                    classes = dict(attrs).get("class") or ""
                    is_flex = "install-more-line" in classes.split()
                    self.stack.append((tag_l, is_flex))

                def handle_endtag(self, tag: str) -> None:
                    tag_l = tag.lower()
                    for idx in range(len(self.stack) - 1, -1, -1):
                        if self.stack[idx][0] == tag_l:
                            del self.stack[idx:]
                            break

                def handle_data(self, data: str) -> None:
                    if self.stack and self.stack[-1][1] and data.strip():
                        violations.append(data.strip())

            _FlexLineParser().feed(doc_html)
            return violations

        # 1) Live docs/index.html must have zero bare direct text children in any .install-more-line
        html = LANDING_HTML.read_text(encoding="utf-8")
        self.assertEqual(
            find_bare_flex_text_nodes(html),
            [],
            msg="docs/index.html .install-more-line flex container has bare direct text (splits across gap)",
        )

        # 2) Table-driven detector verification across 6 synthetic cases (5 failure modes + 1 valid)
        cases = (
            (
                "valid_wrapped_label_and_code",
                '<span class="install-more-line"><span>Source / local dev (<a href="https://example.com">repo</a>):</span> <code>cmd</code><button>Copy</button></span>',
                [],
            ),
            (
                "bare_text_around_anchor_parentheses",
                '<span class="install-more-line">Source / local dev (<a href="https://example.com">repo</a>): <code>cmd</code></span>',
                ["Source / local dev (", "):"],
            ),
            (
                "bare_prefix_text_before_code",
                '<span class="install-more-line">Install: <code>cmd</code><button>Copy</button></span>',
                ["Install:"],
            ),
            (
                "bare_suffix_punctuation_after_anchor",
                '<span class="install-more-line"><a href="https://example.com">repo</a>: <code>cmd</code></span>',
                [":"],
            ),
            (
                "bare_dash_separator_between_elements",
                '<span class="install-more-line"><strong>Label</strong> — <code>cmd</code></span>',
                ["—"],
            ),
            (
                "bare_trailing_note_after_button",
                '<span class="install-more-line"><code>cmd</code><button>Copy</button> (macOS only)</span>',
                ["(macOS only)"],
            ),
        )
        for label, snippet, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_bare_flex_text_nodes(snippet), expected)

    def test_llms_txt_exists_with_required_content_and_sitemap_entry(self) -> None:
        self.assertTrue(LLMS_TXT.is_file(), msg=f"missing llms.txt: {LLMS_TXT}")
        text = LLMS_TXT.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# ward\n"), msg="llms.txt must start with '# ward'")
        for expected in (
            "Claude Code",
            "Codex",
            "macOS",
            "Read-only",
            "zero telemetry",
            "[masked]",
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            f"cargo install --git {REPO_URL}",
            "/plugin marketplace add whereisdw/ward",
            "/plugin install ward@ward",
            PAGES_URL,
            REPO_URL,
            CRATES_URL,
            RAYCAST_STORE_URL,
            RAYCAST_URL,
        ):
            self.assertIn(expected, text, msg=f"llms.txt missing {expected!r}")
        self.assertIn("## Links", text, msg="llms.txt missing ## Links section")
        links_section = text.split("## Links", 1)[1]
        for expected_link in (PAGES_URL, REPO_URL, f"{REPO_URL}/releases/latest", CRATES_URL, RAYCAST_STORE_URL, RAYCAST_URL):
            self.assertIn(expected_link, links_section, msg=f"llms.txt ## Links missing {expected_link!r}")
        for forbidden in ("sk-ant-", "AKIA", "ghp_", "cargo install ward-audit", "whereisdw/homebrew-tap"):
            self.assertNotIn(forbidden, text)

        sitemap_root = ET.fromstring(SITEMAP_XML.read_text(encoding="utf-8"))
        locs = [el.text.strip() for el in sitemap_root.iter() if el.tag.endswith("loc") and el.text]
        self.assertIn(LLMS_URL, locs, msg=f"sitemap.xml missing {LLMS_URL}")

    def test_llms_txt_synced_with_landing_faq_and_workflow_commands(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        self.assertTrue(LLMS_TXT.is_file(), msg=f"missing llms.txt: {LLMS_TXT}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        llms = LLMS_TXT.read_text(encoding="utf-8")

        self.assertIn("## FAQ", llms, msg="llms.txt missing ## FAQ section")
        faq_section = llms.split("## FAQ", 1)[1]

        # Sync all 3 core FAQ questions from landing page FAQPage JSON-LD
        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_blocks = [d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected exactly 1 FAQPage JSON-LD block in docs/index.html")
        entities = faq_blocks[0].get("mainEntity", [])
        self.assertEqual(len(entities), 3, msg="expected 3 FAQ questions in docs/index.html")

        for entry in entities:
            q_name = entry["name"]
            self.assertIn(f"### {q_name}", faq_section, msg=f"llms.txt ## FAQ missing question: {q_name!r}")

        # Core FAQ answer facts (privacy, supported agents, non-Apple Silicon cargo install --git)
        for expected in (
            "read-only",
            "~/.zshrc",
            "zero network calls",
            "zero telemetry",
            "[masked]",
            "~/.local/state/ward/last-audit.json",
            "Claude Code",
            "Codex",
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "Apple Silicon macOS",
            "Intel Mac",
            "Linux",
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            f"cargo install --git {REPO_URL}",
        ):
            self.assertIn(expected, faq_section, msg=f"llms.txt ## FAQ missing expected detail: {expected!r}")

        # Sync daily check, anonymous sharing (--share --markdown), and Raycast install commands
        for expected_cmd in (
            "ward audit --since-last",
            "ward audit --share --since-last | pbcopy",
            "ward audit --share --markdown",
            "ward audit --share --markdown | pbcopy",
            "gh repo clone whereisdw/raycast-ward && cd raycast-ward && npm install && npm run dev",
        ):
            self.assertIn(expected_cmd, llms, msg=f"llms.txt missing synced command: {expected_cmd!r}")

        # Guard against ward-0084, ward-0085, and ward-0082 regressions
        for forbidden in ("cargo install ward-audit", "whereisdw/homebrew-tap", "sk-ant-", "AKIA", "ghp_"):
            self.assertNotIn(forbidden, llms, msg=f"llms.txt contains forbidden string: {forbidden!r}")

    def test_landing_page_has_llms_discovery_links_and_daily_copy_button(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        self.assertRegex(
            html,
            r'<link\b[^>]*\brel="alternate"[^>]*\btype="text/plain"[^>]*\bhref="llms\.txt"[^>]*>',
        )
        footer_match = re.search(r"<footer>(.*?)</footer>", html, flags=re.DOTALL)
        self.assertIsNotNone(footer_match, msg="missing footer element")
        assert footer_match is not None
        self.assertIn('href="llms.txt"', footer_match.group(1))
        self.assertIn(f'href="{CRATES_URL}"', footer_match.group(1))
        self.assertIn('<code id="daily-cmd">ward audit --since-last</code>', html)
        self.assertRegex(
            html,
            r'<button\b[^>]*\bid="copy-daily-btn"[^>]*\bdata-copy-target="daily-cmd"[^>]*>Copy</button>',
        )

    def test_anonymous_sharing_has_markdown_copy_button(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        self.assertIn('<code id="share-markdown-cmd">ward audit --share --markdown | pbcopy</code>', html)
        self.assertRegex(
            html,
            r'<button\b[^>]*\bid="copy-share-markdown-btn"[^>]*\bdata-copy-target="share-markdown-cmd"[^>]*>Copy</button>',
        )

    def _run_chrome_probe(
        self,
        html: str,
        probe_script: str,
        probe_id: str,
        window_size: str,
        timeout: float = CHROME_PROBE_TIMEOUT,
    ) -> dict | None:
        walk_mod = _load_walk_module()
        browser = walk_mod.find_browser()
        if not browser:
            return None
        pattern = re.compile(rf'<pre id="{re.escape(probe_id)}">([^<]+)</pre>')
        with tempfile.TemporaryDirectory(prefix="ward-landing-probe-") as tmp:
            tmp_path = pathlib.Path(tmp)
            probe_page = tmp_path / "index.html"
            injected = html.replace("</body>", f"{probe_script}</body>")
            self.assertIn(probe_id, injected)
            probe_page.write_text(injected, encoding="utf-8")
            for attempt in range(2):
                profile_dir = tmp_path / f"chrome-profile-{attempt}"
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
                    f"--window-size={window_size}",
                    "--virtual-time-budget=2000",
                    "--dump-dom",
                    probe_page.as_uri(),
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
                    self.fail(f"Chrome probe {probe_id} timed out after {timeout:g}s on both attempts")
                m = pattern.search(proc.stdout or "")
                if m is not None:
                    return json.loads(m.group(1))
                if proc.returncode != 0 and attempt == 0:
                    continue
                stderr_text = proc.stderr or ""
                if proc.returncode < 0 and "CVDisplayLinkCreateWithCGDisplay failed" in stderr_text:
                    return None
                self.assertEqual(proc.returncode, 0, msg=stderr_text)
                self.fail(f"probe {probe_id} missing from rendered DOM")
        self.fail(f"Chrome probe {probe_id} failed without output")

    def test_chrome_probe_timeout_salvage_retry_and_double_failure(self) -> None:
        sample_html = "<!doctype html><html><body></body></html>"
        probe_script = "<script>/* ward-unit-probe */</script>"
        fake_walk = mock.Mock()
        fake_walk.find_browser.return_value = "/fake/chrome"

        def _extract_profile_dir(cmd: list[str]) -> str:
            for arg in cmd:
                if arg.startswith("--user-data-dir="):
                    return arg.split("=", 1)[1]
            self.fail(f"missing --user-data-dir in cmd: {cmd}")

        with mock.patch.object(sys.modules[__name__], "_load_walk_module", return_value=fake_walk):
            # 1. Timeout with probe <pre> already in partial stdout -> salvage without retry (bytes and str)
            for label, partial in (
                ("bytes", b'<html><body><pre id="ward-unit-probe">{"salvaged":true}</pre></body></html>'),
                ("str", '<html><body><pre id="ward-unit-probe">{"salvaged":true}</pre></body></html>'),
            ):
                with self.subTest(case=f"salvage_{label}"):
                    calls: list[list[str]] = []

                    def fake_run_salvage(cmd, **_kwargs):
                        calls.append(cmd)
                        raise subprocess.TimeoutExpired(cmd=cmd, timeout=60, output=partial)

                    with mock.patch.object(subprocess, "run", side_effect=fake_run_salvage):
                        res = self._run_chrome_probe(sample_html, probe_script, "ward-unit-probe", "1280,900")
                    self.assertEqual(res, {"salvaged": True})
                    self.assertEqual(len(calls), 1)

            # 2. First attempt times out without probe <pre>, second attempt succeeds with a fresh profile dir
            with self.subTest(case="retry_succeeds"):
                calls = []

                def fake_run_retry(cmd, **_kwargs):
                    calls.append(cmd)
                    if len(calls) == 1:
                        raise subprocess.TimeoutExpired(cmd=cmd, timeout=60, output="<html><body>partial</body>")
                    return subprocess.CompletedProcess(
                        args=cmd,
                        returncode=0,
                        stdout='<html><body><pre id="ward-unit-probe">{"retried":true}</pre></body></html>',
                        stderr="",
                    )

                with mock.patch.object(subprocess, "run", side_effect=fake_run_retry):
                    res = self._run_chrome_probe(sample_html, probe_script, "ward-unit-probe", "1280,900")
                self.assertEqual(res, {"retried": True})
                self.assertEqual(len(calls), 2)
                self.assertNotEqual(_extract_profile_dir(calls[0]), _extract_profile_dir(calls[1]))

            # 3. Both attempts time out without probe <pre> -> fails (never skips) and reports timeout seconds
            with self.subTest(case="both_timeout_fails"):
                calls = []

                def fake_run_fail(cmd, **_kwargs):
                    calls.append(cmd)
                    raise subprocess.TimeoutExpired(cmd=cmd, timeout=60, output="")

                with mock.patch.object(subprocess, "run", side_effect=fake_run_fail):
                    with self.assertRaises(AssertionError) as ctx:
                        self._run_chrome_probe(sample_html, probe_script, "ward-unit-probe", "1280,900", timeout=60)
                self.assertIn("60s", str(ctx.exception))
                self.assertEqual(len(calls), 2)
                self.assertNotEqual(_extract_profile_dir(calls[0]), _extract_profile_dir(calls[1]))

    def test_chrome_probe_headless_crash_retry_and_displayless_fallback(self) -> None:
        sample_html = "<!doctype html><html><body></body></html>"
        probe_script = "<script>/* ward-unit-probe */</script>"
        fake_walk = mock.Mock()
        fake_walk.find_browser.return_value = "/fake/chrome"
        display_err = "ERROR:ui/display/mac/cv_display_link_mac.mm:221] CVDisplayLinkCreateWithCGDisplay failed. CVReturn: -6670"
        ok_stdout = '<html><body><pre id="ward-unit-probe">{"ok":true}</pre></body></html>'

        cases = [
            ("crash_with_probe_salvages", [(-10, ok_stdout, display_err)], {"ok": True}, 1),
            ("signal_crash_retry_succeeds", [(-10, "", display_err), (0, ok_stdout, "")], {"ok": True}, 2),
            ("displayless_sigbus_returns_none", [(-10, "", display_err), (-10, "", display_err)], None, 2),
            ("displayless_sigabrt_returns_none", [(-6, "", display_err), (-6, "", display_err)], None, 2),
            ("non_display_sigsegv_fails", [(-11, "", "segfault"), (-11, "", "segfault")], AssertionError, 2),
            ("nonzero_exit_fails", [(1, "", "bad flag"), (1, "", "bad flag")], AssertionError, 2),
        ]
        with mock.patch.object(sys.modules[__name__], "_load_walk_module", return_value=fake_walk):
            for label, responses, expected, expected_calls in cases:
                with self.subTest(case=label):
                    calls: list[list[str]] = []

                    def fake_run(cmd, _responses=responses, _calls=calls, **_kwargs):
                        idx = len(_calls)
                        _calls.append(cmd)
                        rc, out, err = _responses[idx]
                        return subprocess.CompletedProcess(args=cmd, returncode=rc, stdout=out, stderr=err)

                    with mock.patch.object(subprocess, "run", side_effect=fake_run):
                        if expected is AssertionError:
                            with self.assertRaises(AssertionError):
                                self._run_chrome_probe(sample_html, probe_script, "ward-unit-probe", "1280,900")
                        else:
                            res = self._run_chrome_probe(sample_html, probe_script, "ward-unit-probe", "1280,900")
                            self.assertEqual(res, expected)
                    self.assertEqual(len(calls), expected_calls)
                    if expected_calls == 2:
                        self.assertIn("--disable-gpu-compositing", calls[1])

    def test_chrome_probe_callers_skip_explicitly_when_probe_returns_none(self) -> None:
        caller_methods = (
            ("hero_fold", self.test_hero_key_elements_fit_above_1280x900_fold),
            ("copy_failure", self.test_copy_text_does_not_show_copied_on_failure),
            ("mobile_layout", self.test_mobile_install_command_not_clipped_and_no_overflow),
        )
        with mock.patch.object(self, "_run_chrome_probe", return_value=None):
            for label, method in caller_methods:
                with self.subTest(caller=label):
                    with self.assertRaises(unittest.SkipTest) as ctx:
                        method()
                    self.assertIn("headless Chrome/Chromium", str(ctx.exception))

    def test_copy_text_does_not_show_copied_on_failure(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        # Must check boolean return value of execCommand("copy") and show failure feedback instead of false "Copied".
        self.assertRegex(
            html,
            r'var\s+ok\s*=\s*document\.execCommand\(["\']copy["\']\)|if\s*\(\s*document\.execCommand\(["\']copy["\']\)',
            msg="copyText() must check the boolean return value of document.execCommand('copy')",
        )
        self.assertIn("Copy failed", html, msg="copy handler must provide failure feedback instead of false Copied")

        probe_script = (
            "<script>"
            "(function () {"
            "  Object.defineProperty(navigator, 'clipboard', {"
            "    configurable: true,"
            "    value: { writeText: function () { return Promise.reject(new Error('denied')); } }"
            "  });"
            "  document.execCommand = function () { return false; };"
            "  var btn = document.getElementById('copy-btn');"
            "  btn.click();"
            "  setTimeout(function () {"
            "    var pre = document.createElement('pre');"
            "    pre.id = 'ward-copy-probe';"
            "    pre.textContent = JSON.stringify({ label: btn.textContent });"
            "    document.body.appendChild(pre);"
            "  }, 50);"
            "})();"
            "</script>"
        )
        result = self._run_chrome_probe(html, probe_script, "ward-copy-probe", "1280,900")
        if result is None:
            self.skipTest("no usable headless Chrome/Chromium available for copy failure DOM check")
        self.assertNotEqual(result.get("label"), "Copied", msg=f"false Copied shown on copy failure: {result}")
        self.assertEqual(result.get("label"), "Copy failed", msg=f"unexpected failure label: {result}")

    def test_mobile_install_command_not_clipped_and_no_overflow(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        media_start = re.search(r"@media\s*\(max-width:\s*860px\)\s*\{", html)
        self.assertIsNotNone(media_start, msg="missing @media (max-width: 860px) mobile CSS block")
        assert media_start is not None
        depth = 1
        pos = media_start.end()
        while pos < len(html) and depth > 0:
            if html[pos] == "{":
                depth += 1
            elif html[pos] == "}":
                depth -= 1
            pos += 1
        self.assertEqual(depth, 0, msg="unclosed @media (max-width: 860px) mobile CSS block")
        mobile_css = html[media_start.end():pos - 1]
        self.assertIn(".install-row", mobile_css, msg="mobile CSS must stack .install-row vertically")
        self.assertIn("flex-direction: column", mobile_css, msg="mobile .install-row must use flex-direction: column")
        self.assertIn(".install-cmd", mobile_css, msg="mobile CSS must wrap .install-cmd")

        probe_script = (
            "<script>"
            "(function () {"
            "  var cmd = document.getElementById('install-cmd');"
            "  var btn = document.getElementById('copy-btn');"
            "  var cr = cmd.getBoundingClientRect();"
            "  var br = btn.getBoundingClientRect();"
            "  var out = {"
            "    overflowX: document.documentElement.scrollWidth > window.innerWidth,"
            "    scrollWidth: document.documentElement.scrollWidth,"
            "    innerWidth: window.innerWidth,"
            "    cmdWidth: Math.round(cr.width),"
            "    cmdScrollWidth: cmd.scrollWidth,"
            "    cmdClientWidth: cmd.clientWidth,"
            "    cmdBottom: Math.round(cr.bottom),"
            "    btnTop: Math.round(br.top)"
            "  };"
            "  var pre = document.createElement('pre');"
            "  pre.id = 'ward-mobile-probe';"
            "  pre.textContent = JSON.stringify(out);"
            "  document.body.appendChild(pre);"
            "})();"
            "</script>"
        )
        metrics = self._run_chrome_probe(html, probe_script, "ward-mobile-probe", "390,844")
        if metrics is None:
            self.skipTest("no usable headless Chrome/Chromium available for mobile viewport geometry check")
        self.assertFalse(metrics["overflowX"], msg=f"horizontal overflow at 390x844: {metrics}")
        self.assertGreaterEqual(metrics["cmdWidth"], 260, msg=f"#install-cmd squeezed too narrow on mobile: {metrics}")
        self.assertLessEqual(
            metrics["cmdScrollWidth"],
            metrics["cmdClientWidth"] + 2,
            msg=f"#install-cmd clipped horizontally on mobile: {metrics}",
        )
        self.assertGreaterEqual(
            metrics["btnTop"],
            metrics["cmdBottom"] - 2,
            msg=f"#copy-btn should stack below #install-cmd on mobile: {metrics}",
        )

    def test_landing_page_has_below_fold_faq_and_faqpage_json_ld(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))

        below_fold_match = re.search(r'<section\b[^>]*class="below-fold"[^>]*>.*?</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(below_fold_match, msg="missing .below-fold section")
        faq_match = re.search(r'<section\b[^>]*\bid="faq"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(faq_match, msg="missing #faq section")
        footer_match = re.search(r"<footer>", html)
        self.assertIsNotNone(footer_match, msg="missing footer element")
        assert below_fold_match is not None and faq_match is not None and footer_match is not None

        self.assertLess(below_fold_match.end(), faq_match.start(), msg="#faq must appear below .below-fold")
        self.assertLess(faq_match.end(), footer_match.start(), msg="#faq must appear before <footer>")

        faq_html = faq_match.group(1)
        items = re.findall(r'<div\s+class="faq-item">(.*?)</div>', faq_html, flags=re.DOTALL)
        self.assertEqual(len(items), 3, msg=f"expected 3 core FAQ items, found {len(items)}")

        for expected in (
            "read-only",
            "zero telemetry",
            "[masked]",
            "last-audit.json",
            "Claude Code",
            "Codex",
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "Apple Silicon macOS",
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            f"cargo install --git {REPO_URL}",
        ):
            self.assertIn(expected, faq_html, msg=f"#faq missing expected detail: {expected!r}")

        for forbidden in ("cargo install ward-audit", "whereisdw/homebrew-tap", "sk-ant-", "AKIA", "ghp_"):
            self.assertNotIn(forbidden, faq_html, msg=f"#faq contains forbidden string: {forbidden!r}")

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        parsed = [json.loads(b) for b in blocks]
        faq_blocks = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg=f"expected exactly 1 FAQPage JSON-LD block, found {len(faq_blocks)}")
        faq_ld = faq_blocks[0]
        self.assertEqual(faq_ld.get("@context"), f"{SCHEME}schema.org")

        entities = faq_ld.get("mainEntity")
        self.assertIsInstance(entities, list, msg=f"FAQPage mainEntity must be a list: {faq_ld}")
        self.assertEqual(len(entities), 3, msg=f"expected 3 FAQPage Question entries, found {len(entities)}")

        joined_answers = []
        for entry in entities:
            self.assertEqual(entry.get("@type"), "Question")
            q_name = entry.get("name", "")
            self.assertTrue(q_name, msg=f"empty FAQ Question name: {entry}")
            self.assertIn(f"<dt>{q_name}</dt>", faq_html, msg=f"FAQPage question not matched in visible HTML: {q_name!r}")
            ans = entry.get("acceptedAnswer")
            self.assertIsInstance(ans, dict, msg=f"missing acceptedAnswer: {entry}")
            self.assertEqual(ans.get("@type"), "Answer")
            ans_text = ans.get("text", "")
            self.assertTrue(ans_text, msg=f"empty FAQ Answer text: {entry}")
            joined_answers.append(ans_text)

        all_ld_answers = " ".join(joined_answers)
        for expected in (
            "read-only",
            "zero telemetry",
            "[masked]",
            "Claude Code",
            "Codex",
            "Apple Silicon macOS",
            f"cargo install --git {REPO_URL}",
        ):
            self.assertIn(expected, all_ld_answers, msg=f"FAQPage JSON-LD answers missing {expected!r}")
        self.assertNotIn("cargo install ward-audit", all_ld_answers, msg="ward-0084: FAQPage must use cargo install --git")
        self.assertNotIn("whereisdw/homebrew-tap", all_ld_answers, msg="ward-0085: FAQPage must not reference Lidnight tap")

    def test_landing_page_documents_chained_shell_parsing_and_static_scope(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        below_fold_match = re.search(r'<section\b[^>]*class="below-fold"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(below_fold_match, msg="missing .below-fold section")
        assert below_fold_match is not None
        below_fold = below_fold_match.group(1)

        scope_match = re.search(r'<div\b[^>]*\bid="detection-scope"[^>]*>(.*?)</div>', below_fold, flags=re.DOTALL)
        self.assertIsNotNone(scope_match, msg="missing #detection-scope block inside .below-fold")
        assert scope_match is not None
        scope_html = scope_match.group(1)

        for expected in (
            "&amp;&amp;",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "&gt;",
            "&gt;&gt;",
            "&lt;",
            "Static log analysis",
            "without executing",
            "external scripts",
            "eval",
        ):
            self.assertIn(expected, scope_html, msg=f"#detection-scope missing {expected!r}")
        for forbidden in ("sk-ant-", "AKIA", "ghp_"):
            self.assertNotIn(forbidden, scope_html, msg=f"#detection-scope contains forbidden string: {forbidden!r}")


    def test_landing_page_links_to_all_seo_guides(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")

        faq_match = re.search(r'<section\b[^>]*\bid="faq"[^>]*>.*?</section>', html, flags=re.DOTALL)
        guides_match = re.search(r'<section\b[^>]*\bid="guides"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        footer_match = re.search(r"<footer>", html)
        self.assertIsNotNone(faq_match, msg="missing #faq section")
        self.assertIsNotNone(guides_match, msg="missing #guides section")
        self.assertIsNotNone(footer_match, msg="missing footer element")
        assert faq_match is not None and guides_match is not None and footer_match is not None

        self.assertLess(faq_match.end(), guides_match.start(), msg="#guides must appear below #faq")
        self.assertLess(guides_match.end(), footer_match.start(), msg="#guides must appear before <footer>")

        guides_html = guides_match.group(1)
        self.assertEqual(len(GUIDE_SLUGS), 10)
        for slug in GUIDE_SLUGS:
            guide_file = ROOT / "docs" / slug / "index.html"
            self.assertTrue(guide_file.is_file(), msg=f"missing guide page: {guide_file}")
            self.assertIn(
                f'href="{slug}/"',
                guides_html,
                msg=f"docs/index.html #guides missing relative link to {slug}/",
            )

        more_match = re.search(r'<details\b[^>]*\bid="more-guides"[^>]*>(.*?)</details>', guides_html, flags=re.DOTALL)
        self.assertIsNotNone(more_match, msg="#guides missing collapsed <details id=\"more-guides\">")
        assert more_match is not None
        more_open_tag = re.match(r"<details\b[^>]*>", more_match.group(0))
        self.assertIsNotNone(more_open_tag)
        assert more_open_tag is not None
        self.assertNotRegex(more_open_tag.group(0), r"\bopen\b", msg="#more-guides must be collapsed by default")

        exposed_guides_html = guides_html.replace(more_match.group(0), "")
        exposed_hrefs = re.findall(r'href="([^"]+/)"', exposed_guides_html)
        self.assertEqual(
            exposed_hrefs,
            [
                "claude-code-audit/",
                "codex-audit/",
                "ai-agent-secret-leak-check/",
                "daily-ai-agent-audit/",
            ],
            msg="#guides must expose only the 4 featured guides by default",
        )
        folded_hrefs = re.findall(r'href="([^"]+/)"', more_match.group(1))
        disk_hrefs = {f"{p.parent.name}/" for p in (ROOT / "docs").glob("*/index.html")}
        expected_remaining = disk_hrefs - set(exposed_hrefs)
        self.assertEqual(
            set(folded_hrefs),
            expected_remaining,
            msg=f"#more-guides must hold the remaining {len(expected_remaining)} guides: {folded_hrefs}",
        )
        self.assertEqual(
            len(folded_hrefs),
            len(expected_remaining),
            msg=f"#more-guides contains duplicate links: {folded_hrefs}",
        )

    def test_hero_install_links_to_install_sh_and_explains_first_audit(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        hero_match = re.search(r'<section\b[^>]*\bid="hero-install"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(hero_match, msg="missing #hero-install section")
        assert hero_match is not None
        hero_html = hero_match.group(1)
        details_match = re.search(
            r'<details\b[^>]*\bid="other-install-methods"[^>]*>(.*?)</details>',
            hero_html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(details_match, msg="missing #other-install-methods <details>")
        assert details_match is not None
        exposed_hero = hero_html.replace(details_match.group(0), "")
        details_html = details_match.group(1)

        install_marker = f'<code id="install-cmd" class="install-cmd">{BREW_INSTALL}\nward audit</code>'
        apple_silicon_note = "Apple Silicon Macs only."
        curl_cmd_html = f'<code id="curl-cmd">{ONE_LINE_INSTALL}</code>'
        auto_audit_note = "Runs your first <code>ward audit</code> automatically"
        inspect_link = f'<a id="inspect-install-link" href="{REPO_URL}/blob/main/install.sh">Inspect install.sh</a>'

        self.assertIn(install_marker, exposed_hero, msg="#hero-install missing #install-cmd")
        self.assertIn(apple_silicon_note, exposed_hero, msg="#hero-install missing Apple Silicon note")
        self.assertEqual(
            re.findall(r"<button\b[^>]*>", exposed_hero),
            ['<button type="button" class="copy-btn" id="copy-btn" data-copy-target="install-cmd">'],
            msg="#hero-install exposed area must contain only the single Copy button",
        )
        for folded in ("copy-share-btn", "releases/latest/download/install.sh", "inspect-install-link"):
            self.assertNotIn(folded, exposed_hero, msg=f"#hero-install exposed area must not contain {folded!r}")

        for expected in (curl_cmd_html, auto_audit_note, inspect_link):
            self.assertIn(expected, details_html, msg=f"#other-install-methods missing {expected!r}")

        below_fold_match = re.search(r'<section\b[^>]*class="below-fold"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(below_fold_match, msg="missing .below-fold section")
        assert below_fold_match is not None
        self.assertIn('id="copy-share-btn"', below_fold_match.group(1), msg="copy-share-btn must live in .below-fold")

    def test_public_repo_has_only_customer_files(self) -> None:
        # Internal notes live in the private ops repo; docs/links/L2.md came back once after removal.
        import subprocess
        out = subprocess.run(["git", "ls-files", "docs"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        internal = [f for f in out.split() if f.startswith(("docs/links/", "docs/ai/")) or (f.endswith(".md"))]
        self.assertEqual(internal, [], msg="move internal notes to the private ops repo")

    def test_lidnight_pro_l2_note_in_landing_and_llms_files(self) -> None:
        lidnight_url = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"
        ward_pro_re = re.compile(r"\bward[\s-]+pro\b", re.IGNORECASE)

        raw_html = LANDING_HTML.read_text(encoding="utf-8")
        self.assertIsNone(
            ward_pro_re.search(raw_html),
            msg="forbidden unreleased 'ward Pro' wording present in docs/index.html (ward-0088)",
        )
        hero_match = re.search(
            r'<section\b[^>]*\bid="hero-install"[^>]*>(.*?)</section>',
            raw_html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(hero_match, msg="missing #hero-install section")
        assert hero_match is not None
        self.assertNotIn(
            "lidnight.app",
            hero_match.group(1),
            msg="#hero-install must stay untouched (L2 note belongs below #guides)",
        )

        guides_match = re.search(
            r'<section\b[^>]*\bid="guides"[^>]*>.*?</section>',
            raw_html,
            flags=re.DOTALL,
        )
        footer_match = re.search(r"<footer>", raw_html)
        self.assertIsNotNone(guides_match, msg="missing #guides section")
        self.assertIsNotNone(footer_match, msg="missing footer element")
        assert guides_match is not None and footer_match is not None
        between_guides_and_footer = raw_html[guides_match.end() : footer_match.start()]

        anchor_re = re.compile(
            rf'<a\s+href="{re.escape(lidnight_url)}"[^>]*>Lidnight Pro</a>'
        )
        matching_paragraphs = [
            p
            for p in re.findall(
                r"<p\b[^>]*>.*?</p>",
                between_guides_and_footer,
                flags=re.DOTALL | re.IGNORECASE,
            )
            if anchor_re.search(p)
        ]
        self.assertEqual(
            len(matching_paragraphs),
            1,
            msg="expected 1 <p> with Lidnight Pro L2 link between #guides and <footer>",
        )
        note_html = matching_paragraphs[0]
        note_plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", note_html)).strip()
        for token in (
            "free (MIT)",
            "separate Mac app",
            "($9.99 one-time purchase)",
            "lid closed",
        ):
            with self.subTest(file="docs/index.html", l2_token=token):
                self.assertIn(token.lower(), note_plain.lower())
        self.assertIn(
            "($9.99 one-time purchase)",
            note_plain,
            msg="docs/index.html #overnight-note must show ($9.99 one-time purchase) (ward-0376)",
        )
        self.assertIn(
            'ward audit <span class="flag">--since-last</span>',
            note_html,
            msg="--since-last inside Lidnight Pro note must use <span class=\"flag\">",
        )
        self.assertIn('id="overnight-note-offer"', note_html)
        self.assertIn('id="overnight-note-dismiss"', note_html)
        self.assertIn("2027-01-16T17:00:00+09:00", raw_html)

        for llms_path in (LLMS_TXT, ROOT / "docs" / "llms-full.txt"):
            self.assertTrue(llms_path.is_file(), msg=f"missing {llms_path}")
            text = llms_path.read_text(encoding="utf-8")
            with self.subTest(file=llms_path.name):
                self.assertIsNone(
                    ward_pro_re.search(text),
                    msg=f"forbidden unreleased 'ward Pro' wording present in {llms_path.name} (ward-0088)",
                )
                for token in (
                    lidnight_url,
                    "Lidnight Pro",
                    "free (MIT)",
                    "separate Mac app",
                    "one-time purchase",
                    "lid closed",
                    "ward audit --since-last",
                ):
                    self.assertIn(token, text, msg=f"{llms_path.name} missing {token!r}")

    def test_landing_page_raycast_item_documents_guided_setup_view_table(self) -> None:
        def find_guided_setup_view_violations(item_plain: str) -> list[str]:
            violations: list[str] = []
            lower = item_plain.lower()
            if "guided setup view" not in lower:
                violations.append("missing-guided-setup-view")
            if "enoent" not in lower:
                violations.append("missing-enoent")
            if not re.search(r"copyable\s+homebrew\b[^.]*\bcargo\b", lower):
                violations.append("missing-copyable-brew-cargo")
            if re.search(r"(?:guided setup view|copyable)[^.]*\bcurl\b", lower):
                violations.append("false-copyable-curl")
            if "re-check" not in lower:
                violations.append("missing-recheck")
            if not re.search(r"\bmise\b[^;.)]*symlink[^;.)]*~/\.local/bin/ward", lower):
                violations.append("missing-mise-symlink")
            if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\s+or\s+mise\b|\bcargo\b[^;.)]*\bsymlink\b", lower):
                violations.append("false-cargo-symlink")
            if "~/.cargo/bin/ward" not in lower:
                violations.append("missing-cargo-auto-detect-path")
            elif not re.search(r"~/\.cargo/bin/ward[^;.)]*(?:detected automatically|auto-detected)", lower):
                violations.append("missing-cargo-auto-detect")
            return violations

        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        details_match = re.search(
            r'<details\b[^>]*\bid="other-install-methods"[^>]*>(.*?)</details>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(details_match, msg="missing #other-install-methods <details>")
        assert details_match is not None
        raycast_marker = "<strong>Raycast extension</strong>"
        self.assertIn(raycast_marker, details_match.group(1), msg="#other-install-methods missing Raycast extension item")
        raycast_item = details_match.group(1).split(raycast_marker, 1)[1].split("</div>", 1)[0]
        raycast_plain = " ".join(re.sub(r"<[^>]+>", "", raycast_item).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"docs/index.html Raycast extension item failed guided setup view check: {raycast_plain!r}",
        )

        valid_sample = (
            "Install the ward CLI first (brew install whereisdw/ward/ward; if you installed via mise, "
            "symlink ward to ~/.local/bin/ward first so Raycast detects it; Homebrew, curl, and Cargo at "
            "~/.cargo/bin/ward are detected automatically), then install the extension in one click "
            "from the Raycast Store — run read-only audits right from the ward Raycast extension on macOS. "
            "If the ward CLI is missing on first run, the extension opens a guided setup view instead of a raw "
            "ENOENT error, with copyable Homebrew (Apple Silicon) and Cargo (Intel Mac) install commands and a "
            "re-check action once installed."
        )
        cases = (
            ("valid", valid_sample, []),
            (
                "missing_guided_setup_view",
                valid_sample.replace("guided setup view", "setup screen"),
                ["missing-guided-setup-view"],
            ),
            (
                "missing_enoent",
                valid_sample.replace("ENOENT", "missing binary"),
                ["missing-enoent"],
            ),
            (
                "missing_copyable_brew_cargo",
                valid_sample.replace(
                    "copyable Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "install",
                ),
                ["missing-copyable-brew-cargo"],
            ),
            (
                "false_copyable_curl",
                valid_sample.replace(
                    "Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "Homebrew and curl",
                ),
                ["missing-copyable-brew-cargo", "false-copyable-curl"],
            ),
            (
                "false_copyable_curl_alongside_cargo",
                valid_sample.replace(
                    "Cargo (Intel Mac)",
                    "Cargo (Intel Mac), and curl",
                ),
                ["false-copyable-curl"],
            ),
            (
                "missing_recheck",
                valid_sample.replace("re-check", "retry"),
                ["missing-recheck"],
            ),
            (
                "missing_mise_symlink",
                valid_sample.replace(
                    "if you installed via mise, symlink ward to ~/.local/bin/ward first so Raycast detects it; ",
                    "",
                ),
                ["missing-mise-symlink"],
            ),
            (
                "false_cargo_symlink",
                valid_sample.replace(
                    "if you installed via mise, symlink",
                    "if you installed via mise or Cargo, symlink",
                ),
                ["false-cargo-symlink"],
            ),
            (
                "missing_cargo_auto_detect_path",
                valid_sample.replace(" at ~/.cargo/bin/ward", ""),
                ["missing-cargo-auto-detect-path"],
            ),
            (
                "missing_cargo_auto_detect",
                valid_sample.replace(" are detected automatically", " work"),
                ["missing-cargo-auto-detect"],
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)

    def test_landing_page_runtime_claims_match_measured_412_session_sample(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")

        # 1. Meta, OpenGraph, Twitter, and SoftwareApplication JSON-LD descriptions must not claim unqualified "in seconds"
        for label, pattern in (
            ("meta description", r'<meta\s+name="description"\s+content="([^"]+)"'),
            ("og:description", r'<meta\s+property="og:description"\s+content="([^"]+)"'),
            ("twitter:description", r'<meta\s+name="twitter:description"\s+content="([^"]+)"'),
        ):
            m = re.search(pattern, html)
            self.assertIsNotNone(m, msg=f"missing {label} in docs/index.html")
            assert m is not None
            self.assertNotIn(
                "in seconds",
                m.group(1).lower(),
                msg=f"{label} must not make an unqualified 'in seconds' claim: {m.group(1)!r}",
            )

        ld_blocks = [
            json.loads(b)
            for b in re.findall(
                r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
                html,
                flags=re.DOTALL | re.IGNORECASE,
            )
        ]
        software_ld = next(d for d in ld_blocks if isinstance(d, dict) and d.get("@type") == "SoftwareApplication")
        self.assertNotIn(
            "in seconds",
            software_ld.get("description", "").lower(),
            msg=f"SoftwareApplication description must not make an unqualified 'in seconds' claim: {software_ld.get('description')!r}",
        )

        # 2. Hero subhead must qualify runtime honestly (typical local history vs. large multi-hundred-session logs ~10-20s)
        subhead_match = re.search(r'<p\s+class="subhead">(.*?)</p>', html, flags=re.DOTALL)
        self.assertIsNotNone(subhead_match, msg="missing .subhead paragraph in docs/index.html")
        assert subhead_match is not None
        subhead_plain = " ".join(re.sub(r"<[^>]+>", "", subhead_match.group(1)).split())
        self.assertNotIn(
            "session logs in seconds",
            subhead_plain.lower(),
            msg=f".subhead must not assert 'session logs in seconds' without qualification: {subhead_plain!r}",
        )
        self.assertRegex(
            subhead_plain.lower(),
            r"typical local history[^.]*in seconds",
            msg=f".subhead must qualify 'in seconds' to typical local history: {subhead_plain!r}",
        )
        self.assertRegex(
            subhead_plain.lower(),
            r"multi-hundred-session logs[^.]*~10[–-]20s",
            msg=f".subhead must state ~10-20s for large multi-hundred-session logs: {subhead_plain!r}",
        )

        # 3. Sample output for 412 sessions must match measured ~19.9s (never 2.1s)
        sample_match = re.search(
            r'<div\b[^>]*\bid="hero-sample"[^>]*>.*?<pre>(.*?)</pre>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(sample_match, msg="missing #hero-sample <pre> block in docs/index.html")
        assert sample_match is not None
        sample_plain = " ".join(re.sub(r"<[^>]+>", "", sample_match.group(1)).split())
        self.assertNotIn("2.1s", sample_plain, msg=f"#hero-sample must not contain exaggerated 2.1s duration: {sample_plain!r}")
        self.assertIn(
            "412 sessions · 18,204 agent actions · 19.9s",
            sample_plain,
            msg=f"#hero-sample 412-session sample must reflect measured 19.9s runtime: {sample_plain!r}",
        )


    def test_hero_sample_benefits_and_share_button_match_cli_output(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing landing page: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")

        # 1. Sample output matches real CLI wording ("read or wrote a secret file", not "named a secret file")
        sample_match = re.search(
            r'<div\b[^>]*\bid="hero-sample"[^>]*>.*?<pre>(.*?)</pre>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(sample_match, msg="missing #hero-sample <pre> block in docs/index.html")
        assert sample_match is not None
        sample_text = re.sub(r"<[^>]+>", "", sample_match.group(1))
        self.assertIn(
            "agent actions that read or wrote a secret file",
            sample_text,
            msg="#hero-sample must use the real CLI phrase 'agent actions that read or wrote a secret file'",
        )
        self.assertNotIn(
            "agent actions that named a secret file",
            sample_text,
            msg="#hero-sample must not use outdated 'named a secret file' phrasing",
        )

        # 2. "latest 4:" must show 4 real-format masked lines and zero fake key strings (ward-0082)
        latest_marker = "live-looking secrets sent to the model — latest 4:"
        self.assertIn(latest_marker, sample_text, msg=f"#hero-sample missing {latest_marker!r}")
        after_latest = sample_text.split(latest_marker, 1)[1]
        example_lines = [line for line in after_latest.splitlines() if line.strip()]
        self.assertEqual(
            len(example_lines),
            4,
            msg=f"expected 4 example lines under 'latest 4:', got {len(example_lines)}: {example_lines!r}",
        )
        line_re = re.compile(
            r"^    \d{4}-\d{2}-\d{2}  (?:Claude Code|Codex      )  .+appeared in tool output \[masked\]$"
        )
        for line in example_lines:
            with self.subTest(example_line=line):
                self.assertRegex(line, line_re, msg=f"example line does not match CLI format: {line!r}")
        for forbidden_key in ("sk-ant-", "AKIA", "ghp_", "AIza", "sk_live_", "glpat-", "npm_"):
            self.assertNotIn(
                forbidden_key,
                sample_text,
                msg=f"ward-0082: #hero-sample must not contain fake key prefix {forbidden_key!r}",
            )

        # 3. #hero-benefits 4th check item is concise single-line read-only statement (no FAQ duplication)
        benefits_match = re.search(
            r'<div\b[^>]*\bid="hero-benefits"[^>]*>(.*?)</div>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(benefits_match, msg="missing #hero-benefits in docs/index.html")
        assert benefits_match is not None
        benefit_items = re.findall(r"<li>(.*?)</li>", benefits_match.group(1), flags=re.DOTALL)
        self.assertEqual(len(benefit_items), 4, msg=f"expected 4 items in #hero-benefits, found {len(benefit_items)}")
        fourth_plain = " ".join(re.sub(r"<[^>]+>", " ", benefit_items[3]).split())
        self.assertEqual(
            fourth_plain,
            "✓ Read-only · nothing leaves your Mac.",
            msg=f"#hero-benefits 4th item must be concise single line, got: {fourth_plain!r}",
        )

        # 4. #copy-share-btn label is clearly distinct from install/CLI Copy buttons
        share_btn_match = re.search(
            r'<button\b[^>]*\bid="copy-share-btn"[^>]*>(.*?)</button>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(share_btn_match, msg="missing #copy-share-btn in docs/index.html")
        assert share_btn_match is not None
        share_label = " ".join(re.sub(r"<[^>]+>", "", share_btn_match.group(1)).split())
        self.assertEqual(
            share_label,
            "Copy link blurb",
            msg=f"#copy-share-btn label should be 'Copy link blurb' (not 'Copy share line'), got: {share_label!r}",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
