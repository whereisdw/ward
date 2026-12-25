#!/usr/bin/env python3
"""Offline tests for scripts/ship-fingerprint and the wait block of scripts/release."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent
BASE = "https://whereisdw.github.io/ward/"
SITEMAP = BASE + "sitemap.xml"

# Stands in for python3 on PATH: replaces the HTTP opener with canned pages, then runs the real code.
FAKE_PYTHON = """#!{python}
import io, json, sys, time, urllib.request
code = sys.argv[3]
class Response(io.BytesIO):
    status = 200
class Opener:
    def open(self, url, timeout):
        status, body, delay = json.load(open({pages!r}))[url]
        time.sleep(delay)
        if status != 200:
            raise OSError("HTTP %s" % status)
        return Response(body.encode())
urllib.request.build_opener = lambda *handlers: Opener()
exec(compile(code, "ship-fingerprint", "exec"), {{"__name__": "__main__"}})
"""


def site(a="a", b="b", delays=(0, 0)):
    locs = [BASE + "b/", BASE, "https://example.com/elsewhere"]
    xml = "<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>%s</urlset>" % "".join(
        "<url><loc>%s</loc></url>" % u for u in locs)
    return {SITEMAP: [200, xml, 0], BASE: [200, a, delays[0]], BASE + "b/": [200, b, delays[1]]}


class Fingerprint(unittest.TestCase):
    def run_script(self, pages):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "pages.json").write_text(json.dumps(pages))
            release = {"tag_name": "v1.0.0", "assets": [{"name": "w", "size": 1, "updated_at": "t"}]}
            (d / "release.json").write_text(json.dumps(release))
            (d / "curl").write_text('#!/bin/sh\ncat "%s"\n' % (d / "release.json"))
            (d / "python3").write_text(FAKE_PYTHON.format(python=sys.executable, pages=str(d / "pages.json")))
            for name in ("curl", "python3"):
                (d / name).chmod(0o755)
            env = dict(os.environ, PATH="%s:%s" % (d, os.environ["PATH"]))
            return subprocess.run(["sh", str(SCRIPTS / "ship-fingerprint")], env=env,
                                  capture_output=True, text=True, timeout=30)

    def fields(self, pages):
        r = self.run_script(pages)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"^v1\.0\.0 [0-9a-f]{16} [0-9a-f]{16}\n$")
        return r.stdout.split()

    def assert_unmeasurable(self, pages):
        r = self.run_script(pages)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
        self.assertTrue(r.stderr.startswith("unmeasurable"), r.stderr)

    def test_page_change_moves_only_third_field(self):
        old, new = self.fields(site()), self.fields(site(b="changed"))
        self.assertEqual(old[:2], new[:2])
        self.assertNotEqual(old[2], new[2])

    def test_fetch_order_does_not_matter(self):
        self.assertEqual(self.fields(site(delays=(0.3, 0))), self.fields(site(delays=(0, 0.3))))

    def test_one_failed_page(self):
        pages = site()
        pages[BASE + "b/"] = [404, "", 0]
        self.assert_unmeasurable(pages)

    def test_sitemap_without_pages(self):
        self.assert_unmeasurable({SITEMAP: [200, "<urlset/>", 0]})


class ReleaseWait(unittest.TestCase):
    def wait(self, before, after):
        source = (SCRIPTS / "release").read_text()
        block = source[source.index("# wait:begin"):source.index("# wait:end")]
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "scripts").mkdir()
            fake = d / "scripts" / "ship-fingerprint"
            fake.write_text("#!/bin/sh\n" + ("echo '%s'\n" % after if after else "exit 1\n"))
            fake.chmod(0o755)
            script = "set -eu\nsleep() { :; }\nv=2.0.0\nbefore='%s'\n%s" % (before, block)
            return subprocess.run(["sh", "-c", script], cwd=d, capture_output=True, text=True, timeout=30)

    def test_new_release_passes(self):
        for before in ("v1.0.0 aaaa 1111", "none"):
            self.assertEqual(self.wait(before, "v2.0.0 bbbb 1111").returncode, 0)

    def test_page_only_change_fails(self):
        self.assertNotEqual(self.wait("v2.0.0 aaaa 1111", "v2.0.0 aaaa 2222").returncode, 0)

    def test_unmeasurable_fails(self):
        for after in ("", "none"):
            r = self.wait("v1.0.0 aaaa 1111", after)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("unmeasurable", r.stderr)

    def test_unmeasured_before_with_old_release_fails(self):
        self.assertNotEqual(self.wait("none", "v1.0.0 aaaa 1111").returncode, 0)


if __name__ == "__main__":
    unittest.main()
