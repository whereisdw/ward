#!/usr/bin/env python3
"""Offline tests validating README.md top-level reach and install links."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
README_MD = ROOT / "README.md"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
RAYCAST_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"
BREW_INSTALL = "brew install whereisdw/ward/ward"
ONE_LINE_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
INSPECT_INSTALL_LINK = f"[Inspect install.sh]({REPO_URL}/blob/main/install.sh)"
NON_GUIDE_BASELINE_LINES = 148


def _count_seo_guides() -> int:
    return len(list((ROOT / "docs").glob("*/index.html")))


def _check_readme_line_budget(
    text: str,
    guide_count: int,
    non_guide_baseline: int = NON_GUIDE_BASELINE_LINES,
) -> list[str]:
    """Validate README line budget: fixed non-guide baseline + 1 line per SEO guide."""
    total_lines = len(text.splitlines())
    guides_section = (
        text.split("## Guides", 1)[1].split("## ", 1)[0]
        if "## Guides" in text
        else ""
    )
    guide_bullet_lines = sum(
        1 for ln in guides_section.splitlines() if ln.strip().startswith("- [")
    )
    non_guide_lines = total_lines - guide_bullet_lines
    max_total = non_guide_baseline + guide_count

    errors: list[str] = []
    if non_guide_lines > non_guide_baseline:
        errors.append(
            f"non-guide-bloat: {non_guide_lines} > {non_guide_baseline}"
        )
    if guide_bullet_lines > guide_count:
        errors.append(
            f"extra-guide-bullets: {guide_bullet_lines} > {guide_count}"
        )
    if total_lines > max_total:
        errors.append(
            f"total-line-budget: {total_lines} > {max_total} ({non_guide_baseline} + {guide_count} guides)"
        )
    return errors


class ReadmeReachTests(unittest.TestCase):
    def test_readme_top_contains_landing_install_plugin_and_raycast_links(self) -> None:
        text = README_MD.read_text(encoding="utf-8")
        top = "\n".join(text.splitlines()[:15])

        self.assertIn(f"({PAGES_URL})", top)
        self.assertIn("(#install-apple-silicon-macos)", top)
        self.assertIn("(#claude-code-plugin)", top)
        self.assertIn(f"({RAYCAST_STORE_URL})", top)
        self.assertNotIn(
            f"({RAYCAST_URL})",
            top,
            msg="README.md top link should point to the official Raycast Store, not the source repo",
        )
        self.assertIn(BREW_INSTALL, top)
        self.assertIn(ONE_LINE_INSTALL, top)
        self.assertIn(INSPECT_INSTALL_LINK, top)
        self.assertLess(
            top.index(BREW_INSTALL),
            top.index(ONE_LINE_INSTALL),
            msg="README.md top must show Homebrew before curl install",
        )

    def test_readme_first_code_box_is_homebrew_two_lines_with_truthful_note(self) -> None:
        text = README_MD.read_text(encoding="utf-8")
        m = re.search(r"```sh\n(.*?)\n```\n\n([^\n]+)", text, flags=re.DOTALL)
        self.assertIsNotNone(m, msg="README.md missing top sh code block and follow-up line")
        assert m is not None
        code_lines = [line.strip() for line in m.group(1).strip().splitlines()]
        self.assertEqual(
            code_lines,
            [BREW_INSTALL, "ward audit"],
            msg="README.md first code block must be the two copy-pasteable Homebrew lines",
        )
        note = m.group(2)
        self.assertIn("Apple Silicon Macs only.", note)
        self.assertIn("`brew` does not run an audit for you", note)
        self.assertNotIn("`brew` installs only", note)
        self.assertIn(ONE_LINE_INSTALL, note)
        self.assertIn("runs your first audit right away", note)
        self.assertIn(INSPECT_INSTALL_LINK, note)

        install_sec = text.split("## Install (Apple Silicon macOS)", 1)[1].split("## ", 1)[0]
        self.assertIn(
            f"```sh\n{ONE_LINE_INSTALL}\n```",
            install_sec,
            msg="## Install must keep curl in a fenced sh block for GitHub copy button",
        )
        budget_errors = _check_readme_line_budget(text, _count_seo_guides())
        self.assertEqual(
            budget_errors,
            [],
            msg="README.md line budget exceeded: " + "; ".join(budget_errors),
        )

    def test_readme_line_budget_scales_with_guides_and_catches_bloat(self) -> None:
        def build_readme(non_guide_lines: int, guide_bullets: int, extra_in_guides: int = 0, include_heading: bool = True) -> str:
            if not include_heading:
                return "\n".join(f"line {i}" for i in range(non_guide_lines))
            # "## Guides" and "## License" occupy 2 of the non_guide_lines
            body_count = non_guide_lines - 2 - extra_in_guides
            lines = [f"body {i}" for i in range(body_count)]
            lines.append("## Guides")
            lines.extend(
                f"- [Guide {i}]({PAGES_URL}guide-{i}/)" for i in range(guide_bullets)
            )
            lines.extend(f"extra note {i}" for i in range(extra_in_guides))
            lines.append("## License")
            return "\n".join(lines)

        cases = (
            ("baseline_14_guides", build_readme(148, 14), 14, []),
            ("baseline_15_guides", build_readme(148, 15), 15, []),
            ("future_20_guides", build_readme(148, 20), 20, []),
            ("compact_under_baseline", build_readme(140, 15), 15, []),
            ("non_guide_bloat_by_1", build_readme(149, 15), 15, ["non-guide-bloat", "total-line-budget"]),
            ("extra_guide_bullet", build_readme(148, 16), 15, ["extra-guide-bullets", "total-line-budget"]),
            ("stray_line_inside_guides", build_readme(149, 15, extra_in_guides=1), 15, ["non-guide-bloat", "total-line-budget"]),
            ("missing_guides_heading_bloat", build_readme(150, 0, include_heading=False), 15, ["non-guide-bloat"]),
        )
        for label, sample, guide_count, expected_prefixes in cases:
            with self.subTest(case=label):
                errs = _check_readme_line_budget(sample, guide_count)
                actual_prefixes = [e.split(":", 1)[0] for e in errs]
                self.assertEqual(actual_prefixes, expected_prefixes)

    def test_readme_anchor_targets_and_channel_sections_exist(self) -> None:
        text = README_MD.read_text(encoding="utf-8")

        self.assertIn("## Install (Apple Silicon macOS)", text)
        self.assertIn("### Claude Code plugin", text)
        self.assertIn("/plugin install ward@ward", text)
        self.assertIn("### Raycast extension", text)
        raycast_sec = text.split("### Raycast extension", 1)[1].split("## ", 1)[0]
        self.assertIn(RAYCAST_STORE_URL, raycast_sec)
        self.assertIn(RAYCAST_URL, raycast_sec)
        self.assertLess(
            raycast_sec.index(RAYCAST_STORE_URL),
            raycast_sec.index(RAYCAST_URL),
            msg="### Raycast extension must list the official Raycast Store install before the source repo",
        )
        self.assertIn(
            "gh repo clone whereisdw/raycast-ward && cd raycast-ward && npm install && npm run dev",
            raycast_sec,
        )

    def test_readme_raycast_extension_states_ward_cli_prerequisite_before_store_link(self) -> None:
        text = README_MD.read_text(encoding="utf-8")
        raycast_sec = text.split("### Raycast extension", 1)[1].split("## ", 1)[0]
        self.assertIn("ward CLI", raycast_sec, msg="### Raycast extension must state ward CLI prerequisite")
        self.assertIn(BREW_INSTALL, raycast_sec, msg="### Raycast extension must include brew install whereisdw/ward/ward")
        self.assertIn(RAYCAST_STORE_URL, raycast_sec, msg="### Raycast extension missing Raycast Store URL")
        self.assertLess(
            raycast_sec.index("ward CLI"),
            raycast_sec.index(RAYCAST_STORE_URL),
            msg="### Raycast extension must mention ward CLI before the Raycast Store link",
        )
        self.assertLess(
            raycast_sec.index(BREW_INSTALL),
            raycast_sec.index(RAYCAST_STORE_URL),
            msg="### Raycast extension must show brew install whereisdw/ward/ward before the Raycast Store link",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
