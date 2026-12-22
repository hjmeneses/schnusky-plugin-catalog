"""Pruebas sin red del generador: python -I -m unittest discover -s tools"""

import unittest

import binary_scan as bs
import build_catalog as bc

ITEM = """<div class="structItem structItem--resource js-inlineModContainer" data-author="x">
<div class="structItem-title">
  {label}
  <a href="/forum/resources/{slug}.{id}/" class="" data-tp-primary="on">{title}</a>
  {version}
</div>
<dl class="pairs pairs--rows structItem-metaItem structItem-metaItem--lastUpdate">
  <dt>Updated</dt><dd><a href="/x"><time class="u-dt" datetime="2026-12-18T18:11:21+0000">x</time></a></dd>
</dl>
</div>"""


def item(id_, title, version="", label=""):
    v = f'<span class="u-muted">{version}</span>' if version else ""
    return ITEM.format(label=label, slug=title.lower(), id=id_, title=title, version=v)


class VersionTest(unittest.TestCase):
    def v(self, s):
        return bc.Version.parse(s)

    def test_order(self):
        self.assertLess(self.v("1.9.11"), self.v("1.9.12"))
        self.assertLess(self.v("0.2.7"), self.v("2.0"))
        self.assertEqual(self.v("v3.2.2"), self.v("3.2.2"))
        self.assertEqual(self.v("1.0"), self.v("1.0.0"))
        self.assertLess(self.v("2.0.0-beta1"), self.v("2.0.0"))

    def test_prerelease(self):
        self.assertTrue(self.v("2.0.0-rc1").pre)
        self.assertTrue(self.v("0.5.0 beta").pre)
        self.assertFalse(self.v("1.2.3").pre)
        self.assertFalse(self.v("1.0.0+abc123").pre)

    def test_not_versions(self):
        self.assertIsNone(self.v("2020-05-17"))  # Multiple RTMP outputs
        self.assertIsNone(self.v(""))
        self.assertIsNone(self.v("latest"))


class ForumTest(unittest.TestCase):
    def test_label_before_title(self):
        label = '<a href="/forum/plugins/?prefix_id=5" class="labelLink"><span class="label">Semi-free</span></a>'
        body = bc.ITEM_SPLIT.join(["cabecera", item("1445", "Teleport", "0.8.1")[len(bc.ITEM_SPLIT):],
                                   item("1755", "Teleprompter", "1.4", label)[len(bc.ITEM_SPLIT):]])
        items = bc.parse_forum_list(body)
        self.assertEqual([(i["id"], i["title"], i["version"]) for i in items],
                         [("1445", "Teleport", "0.8.1"), ("1755", "Teleprompter", "1.4")])
        self.assertEqual(items[0]["updated"], "2026-12-18")
        self.assertEqual(items[1]["url"], "https://obsproject.com/forum/resources/teleprompter.1755/")

    def test_page(self):
        body = ('<h1 class="p-title-value">Move <span class="u-muted">3.2.2</span></h1>'
                '<dt>Last update</dt>\n<dd><time class="u-dt" datetime="2026-11-14T17:01:03+0000">x</time></dd>'
                '<dt>Supported Platforms</dt><dd><ol class="listInline"><li>Windows</li><li>macOS</li></ol></dd>'
                '<dt>Minimum OBS Studio Version</dt><dd>25.0.0</dd>'
                '<dt>Source Code URL</dt><dd><a href="https://github.com/exeldro/obs-move-transition" '
                'class="link link--external">https://github.com/exeldro/obs-move-transiti…</a></dd>')
        self.assertEqual(bc.parse_forum_page(body), {
            "version": "3.2.2", "updated": "2026-11-14", "platforms": ["Windows", "macOS"],
            "minObsText": "25.0.0", "repo": "exeldro/obs-move-transition"})
        self.assertEqual(bc.parse_forum_page('<h1 class="p-title-value"> Doom Transition </h1>')["version"], "")
        self.assertIsNone(bc.parse_forum_page("<html>otra cosa</html>"))

    def test_github_repo(self):
        g = bc.github_repo
        self.assertEqual(g("https://github.com/a/b.git"), "a/b")
        self.assertEqual(g("https://github.com/a/b/tree/main/src"), "a/b")
        self.assertEqual(g("http://www.github.com/a/b/"), "a/b")
        self.assertIsNone(g("https://github.com/a"))
        self.assertIsNone(g("https://github.com/sponsors/a"))
        self.assertIsNone(g("https://gitlab.com/a/b"))


class MergeTest(unittest.TestCase):
    def test_sources_correct_the_forum(self):
        forum = {"913": {"title": "Move", "url": "https://obsproject.com/forum/resources/move.913/"},
                 "5": {"title": "Viejo", "url": "https://obsproject.com/forum/resources/viejo.5/"}}
        sources = {"forum:913": {"name": "Move", "repo": "exeldro/obs-move-transition", "modules": ["move-transition"]},
                   "forum:5": {"skip": "abandonado"},
                   "github:a/b": {"name": "B", "repo": "a/b", "modules": ["b"]}}
        e = bc.merge_entries(sources, forum)
        self.assertEqual(sorted(e), ["forum:913", "github:a/b"])
        self.assertEqual(e["forum:913"]["modules"], ["move-transition"])
        self.assertEqual(e["forum:913"]["repoFrom"], "manual")
        self.assertTrue(e["forum:913"]["curated"])
        self.assertEqual(e["forum:913"]["forum"], "https://obsproject.com/forum/resources/move.913/")

    def test_automatic_entry(self):
        e = bc.merge_entries({}, {"7": {"title": "Nuevo", "url": "https://obsproject.com/forum/resources/nuevo.7/"}})
        self.assertEqual(e["forum:7"], {"name": "Nuevo", "forum": "https://obsproject.com/forum/resources/nuevo.7/",
                                        "modules": [], "curated": False})


class OriginRuleTest(unittest.TestCase):
    entry = {"repo": "exeldro/obs-move-transition", "forum": "https://obsproject.com/forum/resources/move.913/"}

    def test_allowed(self):
        ok = bc.url_allowed
        self.assertTrue(ok("https://github.com/exeldro/obs-move-transition/releases/download/3.2.2/a.zip", self.entry))
        self.assertTrue(ok("https://obsproject.com/forum/resources/913/download", self.entry))

    def test_rejected(self):
        ok = bc.url_allowed
        self.assertFalse(ok("https://github.com/otro/obs-move-transition/releases/download/3.2.2/a.zip", self.entry))
        self.assertFalse(ok("https://github.com/exeldro/obs-move-transition-x/releases/download/1/a.zip", self.entry))
        self.assertFalse(ok("https://obsproject.com/forum/resources/914/download", self.entry))
        self.assertFalse(ok("https://example.com/a.zip", self.entry))


class CombineTest(unittest.TestCase):
    def gh(self, version):
        return {"version": version, "date": "2026-12-10",
                "assets": [{"name": "a.zip", "url": "https://github.com/o/r/releases/download/x/a.zip", "size": 1}]}

    def test_github_and_forum_agree(self):
        stable, beta = bc.combine({}, "913", {"version": "3.2.2"}, self.gh("3.2.2"), None, None)
        self.assertEqual(stable["from"], ["forum", "github"])
        self.assertEqual(stable["assets"][0]["name"], "a.zip")
        self.assertIsNone(beta)

    def test_forum_ahead_of_github(self):  # jrDockie: el foro va adelante
        stable, _ = bc.combine({}, "913", {"version": "2.0", "date": "2026-12-01"}, self.gh("0.2.7"), None, None)
        self.assertEqual((stable["version"], stable["from"]), ("2.0", ["forum"]))
        self.assertEqual(stable["assets"][0]["url"], "https://obsproject.com/forum/resources/913/download")

    def test_github_ahead_of_forum(self):  # Tuna: GitHub va adelante
        stable, _ = bc.combine({}, "1", {"version": "1.9.11"}, self.gh("1.9.12"), None, None)
        self.assertEqual((stable["version"], stable["from"]), ("1.9.12", ["github"]))

    def test_beta_only_if_newer(self):
        _, beta = bc.combine({}, None, {}, self.gh("2.0.0"), self.gh("1.9.0-beta"), None)
        self.assertIsNone(beta)
        _, beta = bc.combine({}, None, {}, self.gh("2.0.0"), self.gh("2.1.0-beta"), None)
        self.assertEqual(beta["version"], "2.1.0-beta")


class BareReleaseTest(unittest.TestCase):  # exeldro/obs-gradient-source 0.3.3: release sin archivos
    def releases(self, *rels):
        import json
        body = json.dumps([{"tag_name": t, "published_at": "2025-11-11T00:00:00Z",
                            "assets": [{"name": "a.zip", "browser_download_url": "u", "size": 1}] if files else []}
                           for t, files in rels]).encode()
        old = bc.fetch
        bc.fetch = lambda url, headers=None: (200, body)
        try:
            return bc.read_github("o/r", None)
        finally:
            bc.fetch = old

    def test_only_bare(self):  # Gradient Source: nada con archivos, la versión sale del foro
        stable, beta, bare = self.releases(("0.3.3", False), ("0.3.2", False))
        self.assertEqual((stable, beta, bare), (None, None, "0.3.3"))
        stable, _ = bc.combine({}, "1172", {"version": "0.3.2"}, stable, beta, None)
        self.assertEqual((stable["version"], stable["from"]), ("0.3.2", ["forum"]))
        # Si el foro publica la 0.3.3, se baja del foro
        stable, _ = bc.combine({}, "1172", {"version": "0.3.3"}, None, None, None)
        self.assertEqual(stable["assets"][0]["url"], "https://obsproject.com/forum/resources/1172/download")

    def test_bare_newer_than_files(self):  # el último sin archivos: cuenta el anterior que sí tiene
        stable, _, bare = self.releases(("2.0", False), ("1.9", True))
        self.assertEqual((stable["version"], bare), ("1.9", "2.0"))

    def test_bare_older_is_not_noted(self):
        _, _, bare = self.releases(("2.0", True), ("1.9", False))
        self.assertIsNone(bare)

    def test_previous_bare_not_reused(self):  # catálogos de antes de la regla
        prev = {"stable": {"version": "0.3.3", "date": "x", "assets": [], "from": ["github"]},
                "seen": {"githubNoFiles": "0.3.3"}}
        self.assertEqual(bc.previous_github(prev), (None, None, "0.3.3"))


class BinaryPickTest(unittest.TestCase):
    def pick(self, *names):
        a = bs.pick_windows_asset([{"name": n, "url": "u", "size": 1} for n in names])
        return a["name"] if a else None

    def test_prefers_windows_zip(self):
        self.assertEqual(self.pick("p-1.0-macos-universal.pkg", "p-1.0-x86_64-linux-gnu.deb",
                                   "p-1.0-windows-x64-Installer.exe", "p-1.0-windows-x64.zip"),
                         "p-1.0-windows-x64.zip")

    def test_source_in_name_is_not_junk(self):  # obs-async-source-duplication
        self.assertEqual(self.pick("obs-async-source-duplication-0.4.1-obs27-Windows.zip"),
                         "obs-async-source-duplication-0.4.1-obs27-Windows.zip")

    def test_rejects_other_platforms_and_debug(self):
        self.assertIsNone(self.pick("p-macos-universal.zip", "p.so", "p-src.tar.gz", "p-debug-symbols.zip",
                                    "p-arm64.zip", "p-win32.zip"))

    def test_generic_zip_and_bare_dll(self):
        self.assertEqual(self.pick("Bango.Cat.zip"), "Bango.Cat.zip")
        self.assertEqual(self.pick("autostarter.dll", "autostarter.zip"), "autostarter.dll")  # seguro de Windows

    def test_version_with_32_is_fine(self):
        self.assertEqual(self.pick("p-1.32.0-windows.zip"), "p-1.32.0-windows.zip")

    def test_portable_zip_before_installer(self):  # Flood-Tuber: Inno Setup 6.3+ que innoextract 1.9 no lee
        self.assertEqual(self.pick("FloodTuber-Installer-1.3.0.exe", "FloodTuber-Portable-v1.3.0.zip"),
                         "FloodTuber-Portable-v1.3.0.zip")

    def test_qt(self):
        self.assertEqual(bs.qt_major(["KERNEL32.dll", "Qt6Core.dll", "obs.dll"]), 6)
        self.assertIsNone(bs.qt_major(["obs.dll"]))


class ScanRetryTest(unittest.TestCase):
    """Si el primer artefacto falla o no trae módulos, se prueba el siguiente (sin red: scan_asset falso)."""

    def setUp(self):
        self.real, self.tried = bc.scan_asset, []

    def tearDown(self):
        bc.scan_asset = self.real

    def run_scan(self, answers, names, max_downloads=40):
        def fake(_bs, asset, _tmp):
            self.tried.append(asset["name"])
            return dict(answers[asset["name"]])
        bc.scan_asset = fake
        e = {"name": "P", "modules": [], "modulesFrom": None, "seen": {}, "updated": "2026-12-20", "beta": None,
             "stable": {"version": "1.0", "from": "github", "assets": [{"name": n, "url": "u", "size": 1} for n in names]}}
        bc.scan_binaries({"forum:1": e}, {}, max_downloads, 60)
        return e

    def test_falls_back_to_next(self):
        e = self.run_scan({"p-windows.zip": {"error": "no se pudo abrir"}, "p-windows.exe": {"modules": ["p"], "via": "7z"}},
                          ["p-windows.exe", "p-windows.zip"])
        self.assertEqual(self.tried, ["p-windows.zip", "p-windows.exe"])
        self.assertEqual(e["modules"], ["p"])
        self.assertEqual(e["seen"]["binary"]["asset"], "p-windows.exe")
        self.assertTrue(e["seen"]["binary"]["stamp"].endswith("|p-windows.zip"))  # el sello sigue al primero

    def test_first_good_stops(self):
        e = self.run_scan({"p-windows.zip": {"modules": ["p"], "via": "zip"}}, ["p-windows.exe", "p-windows.zip"])
        self.assertEqual(self.tried, ["p-windows.zip"])
        self.assertNotIn("asset", e["seen"]["binary"])

    def test_all_fail_keeps_first_error(self):
        e = self.run_scan({"p-windows.zip": {"error": "a"}, "p-windows.exe": {"modules": [], "via": None}},
                          ["p-windows.exe", "p-windows.zip"])
        self.assertEqual(e["seen"]["binary"]["error"], "a")
        self.assertEqual(e["modules"], [])

    def test_budget_limits_retries(self):
        self.run_scan({"p-windows.zip": {"error": "a"}}, ["p-windows.exe", "p-windows.zip"], max_downloads=1)
        self.assertEqual(self.tried, ["p-windows.zip"])


class ScanKindTest(unittest.TestCase):
    """Qué cuenta como error y qué como "no trae plugin", y qué se vuelve a revisar al subir el escáner."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def file(self, name, data):
        import os
        p = os.path.join(self.dir.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_installer_kind(self):
        self.assertEqual(bs.installer_kind(self.file("a.exe", b"MZ..Inno Setup Setup Data (6.7.0) (u)")), "Inno Setup 6.7.0")
        self.assertEqual(bs.installer_kind(self.file("b.exe", b"MZ..Nullsoft Install System")), "NSIS")
        self.assertEqual(bs.installer_kind(self.file("c.exe", b"MZ..PyInstaller..")), "PyInstaller")
        self.assertIsNone(bs.installer_kind(self.file("d.exe", b"MZ....")))

    def test_build_folder_zip_is_no_plugin(self):  # Celestial Hymns: carpeta de CMake con CompilerIdC.exe
        import zipfile
        p = self.file("x-Windows.zip", b"")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("CMakeFiles/CompilerIdC/CompilerIdC.exe", b"MZ....")
            z.writestr("CMakeCache.txt", b"x")
        with self.assertRaises(bs.NoPlugin):
            bs.scan(p)

    def test_no_plugin_is_not_error(self):
        p = self.file("x.zip", b"")
        import zipfile
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("readme.txt", b"linux only")
        r = bc.scan_asset(type("M", (), {"download": staticmethod(lambda *a: None), "scan": staticmethod(bs.scan),
                                         "NoPlugin": bs.NoPlugin})(), {"name": "x.zip", "url": "u"}, self.dir.name)
        self.assertIn("none", r)
        self.assertNotIn("error", r)

    def test_rescan_only_errors(self):
        ok, err = {"stamp": "2|1.0|p.zip", "modules": ["p"]}, {"stamp": "2|1.0|p.exe", "error": "x"}
        self.assertTrue(bc.same_scan(ok, "3|1.0|p.zip", 2))
        self.assertFalse(bc.same_scan(err, "3|1.0|p.exe", 2))
        self.assertFalse(bc.same_scan(ok, "3|1.1|p.zip", 2))  # versión nueva del plugin
        self.assertFalse(bc.same_scan(ok, "3|1.0|p.zip", 3))  # FULL_SCAN subió: todo de nuevo
        self.assertTrue(bc.same_scan(err, "2|1.0|p.exe", 2))  # mismo sello: no se reintenta


if __name__ == "__main__":
    unittest.main()
