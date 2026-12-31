"""Offline regression tests for Cargo.toml [package.metadata.binstall] (ward-0432 / ward-0084)."""
import pathlib
import re
import tomllib
import unittest
import urllib.parse

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
CARGO_TOML = REPO_ROOT / "Cargo.toml"
RELEASE_SCRIPT = REPO_ROOT / "scripts/release"
INSTALL_SCRIPT = REPO_ROOT / "install.sh"

EXPECTED_TARGET = "aarch64-apple-darwin"
EXPECTED_ASSET = "ward-darwin-arm64.tar.gz"


def load_cargo_manifest() -> dict:
    with CARGO_TOML.open("rb") as f:
        return tomllib.load(f)


def expand_binstall_template(template: str, variables: dict[str, str]) -> str:
    def _sub(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if key not in variables:
            raise KeyError(f"unexpected binstall template variable: {key!r}")
        return variables[key]

    return re.sub(r"\{\s*([a-zA-Z0-9_-]+)\s*\}", _sub, template)


class CargoBinstallMetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = load_cargo_manifest()
        cls.pkg = cls.manifest["package"]
        cls.binstall = cls.pkg["metadata"]["binstall"]
        cls.overrides = cls.binstall["overrides"]

    def test_package_and_bin_basics(self) -> None:
        self.assertEqual(self.pkg["name"], "ward-audit")
        parsed_repo = urllib.parse.urlparse(self.pkg["repository"])
        self.assertEqual(parsed_repo.scheme, "https")
        self.assertEqual(parsed_repo.netloc, "github.com")
        self.assertEqual(parsed_repo.path, "/whereisdw/ward")
        self.assertRegex(self.pkg["version"], r"^\d+\.\d+\.\d+")
        self.assertIn("Cargo.toml", self.pkg.get("include", []))

        bins = [b["name"] for b in self.manifest.get("bin", [])]
        self.assertIn("ward", bins)

    def test_binstall_apple_silicon_only_policy_ward_0084(self) -> None:
        self.assertIn("quick-install", self.binstall.get("disabled-strategies", []))
        # Top-level pkg-url must not be set so non-Apple-Silicon targets do not download darwin-arm64.
        self.assertNotIn("pkg-url", self.binstall)
        self.assertEqual(list(self.overrides.keys()), [EXPECTED_TARGET])

    def test_aarch64_apple_darwin_override_fields(self) -> None:
        darwin = self.overrides[EXPECTED_TARGET]
        self.assertEqual(
            darwin.get("pkg-url"),
            f"{{ repo }}/releases/download/v{{ version }}/{EXPECTED_ASSET}",
        )
        self.assertEqual(darwin.get("bin-dir"), "{ bin }{ binary-ext }")
        self.assertEqual(darwin.get("pkg-fmt"), "tgz")

    def test_expanded_url_and_bin_path_match_release_and_install_scripts(self) -> None:
        darwin = self.overrides[EXPECTED_TARGET]
        repo = self.pkg["repository"]
        version = self.pkg["version"]
        variables = {
            "repo": repo,
            "version": version,
            "bin": self.manifest["bin"][0]["name"],
            "binary-ext": "",
        }
        resolved_url = expand_binstall_template(darwin["pkg-url"], variables)
        resolved_bin = expand_binstall_template(darwin["bin-dir"], variables)

        self.assertEqual(
            resolved_url,
            f"{repo}/releases/download/v{version}/{EXPECTED_ASSET}",
        )
        self.assertEqual(resolved_bin, "ward")

        release_src = RELEASE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn(f'repo_url="{repo}"', release_src)
        self.assertIn(f'tar -czf "$out/{EXPECTED_ASSET}" -C target/release ward', release_src)
        self.assertIn(f'releases/download/v$v/{EXPECTED_ASSET}', release_src)

        install_src = INSTALL_SCRIPT.read_text(encoding="utf-8")
        self.assertIn(f"Darwin-arm64) asset={EXPECTED_ASSET} ;;", install_src)


if __name__ == "__main__":
    unittest.main()
