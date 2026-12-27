#!/usr/bin/env python3
"""Regression tests ensuring docs/og-card.svg and docs/og-card.png show Homebrew install first."""
import pathlib
import struct
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
OG_CARD_SVG = ROOT / "docs" / "og-card.svg"
OG_CARD_PNG = ROOT / "docs" / "og-card.png"

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
EXPECTED_BREW_CMD = "brew install whereisdw/ward/ward && ward audit"
FORBIDDEN_INSTALL_STRINGS = (
    "curl -fsSL",
    "curl | sh",
    "| sh",
    "install.sh",
    "cargo install ward-audit",
    "whereisdw/homebrew-tap",
    "ward Pro",
)


class OgCardBrewTests(unittest.TestCase):
    def test_og_card_svg_footer_shows_brew_install_and_no_curl(self) -> None:
        self.assertTrue(OG_CARD_SVG.is_file(), msg=f"missing {OG_CARD_SVG}")
        svg_text = OG_CARD_SVG.read_text(encoding="utf-8")
        root = ET.fromstring(svg_text)
        self.assertTrue(root.tag.endswith("svg"), msg=f"unexpected root tag: {root.tag}")
        self.assertEqual(root.attrib.get("width"), "1200")
        self.assertEqual(root.attrib.get("height"), "630")
        self.assertEqual(root.attrib.get("viewBox"), "0 0 1200 630")

        text_nodes = [
            "".join(el.itertext()).strip()
            for el in root.iter()
            if el.tag.endswith("text")
        ]
        self.assertIn(
            EXPECTED_BREW_CMD,
            text_nodes,
            msg=f"docs/og-card.svg must display {EXPECTED_BREW_CMD!r} in a <text> element",
        )
        self.assertIn(
            "brew install whereisdw/ward/ward &amp;&amp; ward audit",
            svg_text,
            msg="docs/og-card.svg must XML-escape && as &amp;&amp; in the brew install bar",
        )
        for forbidden in FORBIDDEN_INSTALL_STRINGS:
            self.assertNotIn(
                forbidden,
                svg_text,
                msg=f"docs/og-card.svg must not contain {forbidden!r}",
            )
        for required in ("ward", "Claude Code", "Codex", "last 7 days", "Read-only", "[masked]"):
            self.assertIn(
                required,
                svg_text,
                msg=f"docs/og-card.svg missing required text {required!r}",
            )

    def test_og_card_png_is_valid_1200x630_and_synced_with_svg(self) -> None:
        self.assertTrue(OG_CARD_PNG.is_file(), msg=f"missing {OG_CARD_PNG}")
        data = OG_CARD_PNG.read_bytes()
        self.assertTrue(data.startswith(PNG_MAGIC), msg="docs/og-card.png missing PNG signature")
        self.assertGreaterEqual(len(data), 5000, msg=f"docs/og-card.png unexpectedly small: {len(data)} bytes")
        self.assertEqual(data[12:16], b"IHDR", msg="docs/og-card.png missing IHDR chunk")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual(
            (width, height),
            (1200, 630),
            msg=f"docs/og-card.png must be 1200x630, got {width}x{height}",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
