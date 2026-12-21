"""H0: ¿el foro de OBS responde a un runner de GitHub? (SPEC.md, sección 11)

Pide la lista de plugins por última actualización y 3 páginas de recurso, e
imprime el estado HTTP y las versiones leídas. También sigue la descarga de un
release de GitHub para ver a qué host del CDN redirige (SPEC.md, sección 9, punto 8).
Solo lee; no escribe nada.
"""

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

UA = "schnusky-plugin-catalog/0.0 (+https://github.com/hjmeneses/schnusky-plugin-catalog)"
FORUM = "https://obsproject.com/forum/resources/"
LIST = FORUM + "categories/obs-studio-plugins.6/?order=last_update"
PAGES = ["move.913/", "3d-effect.1692/", "advanced-scene-switcher.395/"]
RELEASE_REPO = "exeldro/obs-move-transition"

TITLE = re.compile(
    r'<div class="structItem-title">\s*<a href="(/forum/resources/[^"/]+\.(\d+)/)"[^>]*>'
    r'(.*?)</a>(?:\s*<span class="u-muted">([^<]*)</span>)?',
    re.S,
)
H1 = re.compile(r'<h1 class="p-title-value">(.*?)</h1>', re.S)
MUTED = re.compile(r'<span class="u-muted">([^<]+)</span>')
TAGS = re.compile(r"<[^>]+>")


def plain(s):
    return " ".join(html.unescape(TAGS.sub("", s)).split())


def get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.geturl(), dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, url, dict(e.headers), e.read()


def show_headers(h):
    keys = ("Server", "CF-Ray", "CF-Cache-Status", "Content-Type", "Retry-After")
    return ", ".join(f"{k}={h[k]}" for k in keys if k in h)


def main():
    ok = True

    status, _, headers, body = get(LIST)
    items = TITLE.findall(body.decode("utf-8", "replace")) if status == 200 else []
    print(f"LISTA {status} ({len(body)} bytes) {show_headers(headers)}")
    print(f"  plugins leídos: {len(items)}")
    for _, rid, title, version in items[:5]:
        print(f"  {rid:>5}  {plain(title)}  {plain(version)}")
    ok &= status == 200 and len(items) > 0

    for page in PAGES:
        time.sleep(1)
        status, _, headers, body = get(FORUM + page)
        m = H1.search(body.decode("utf-8", "replace")) if status == 200 else None
        v = MUTED.search(m.group(1)) if m else None
        print(f"PÁGINA {page} {status} {show_headers(headers)}")
        print(f"  título: {plain(m.group(1)) if m else '-'}  versión: {v.group(1).strip() if v else '-'}")
        ok &= bool(v)

    token = os.environ.get("GITHUB_TOKEN", "")
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    status, _, _, body = get(f"https://api.github.com/repos/{RELEASE_REPO}/releases/latest", auth)
    if status == 200:
        assets = json.loads(body).get("assets", [])
        if assets:
            url = assets[0]["browser_download_url"]
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                print(f"DESCARGA {urlparse(url).netloc}{urlparse(url).path}")
                print(f"  final: {r.status} host={urlparse(r.geturl()).netloc}")
    else:
        print(f"DESCARGA: API de GitHub respondió {status}")

    print("RESULTADO:", "el foro responde" if ok else "el foro NO responde bien desde aquí")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
