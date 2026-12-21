"""Pruebas sin red del generador: python -I -m unittest discover -s tools"""

import unittest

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
        self.assertEqual(items[0]["updated"], "2026-12-18T18:11:21+0000")

    def test_page(self):
        body = ('<h1 class="p-title-value">Move <span class="u-muted">3.2.2</span></h1>'
                '<dt>Last update</dt>\n<dd><time class="u-dt" datetime="2026-11-14T17:01:03+0000">x</time></dd>')
        self.assertEqual(bc.parse_forum_page(body), ("3.2.2", "2026-11-14"))
        self.assertEqual(bc.parse_forum_page('<h1 class="p-title-value"> Doom Transition </h1>'), ("", None))
        self.assertEqual(bc.parse_forum_page("<html>otra cosa</html>"), (None, None))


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


if __name__ == "__main__":
    unittest.main()
