"""Genera v1/catalog.json desde data/sources.json (SPEC.md, secciones 6 y 7).

Uso: python -I tools/build_catalog.py --sources data/sources.json --out out/v1/catalog.json
     [--previous out/v1/catalog.json] [--max-pages 5]

Solo biblioteca estándar. Sale con 1 (y no escribe nada) si salta una alarma.
"""

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

SCHEMA = "1.0"
UA = "schnusky-plugin-catalog/1.0 (+https://github.com/hjmeneses/schnusky-plugin-catalog)"
FORUM = "https://obsproject.com/forum/"
FORUM_LIST = FORUM + "plugins/?order=last_update&page={}"
FORUM_DELAY = 1.0  # s entre peticiones al foro
MIN_KEEP = 0.8  # alarma si las entradas con versión caen más del 20 %
SLOTS = 4  # corridas por día: cada página de recurso se lee una vez al día


# ---------------------------------------------------------------- versiones

PRE = re.compile(r"(alpha|beta|rc|pre|preview|dev|test|nightly)|^[-.]?[ab]\d*$", re.I)


class Version:
    """Versión comparable. parse() devuelve None si el texto no es una versión."""

    def __init__(self, text, nums, rest):
        self.text, self.nums, self.rest = text, nums, rest
        self.pre = bool(rest) and bool(PRE.search(rest) or rest.startswith("-"))

    @staticmethod
    def parse(text):
        if not text:
            return None
        s = text.strip()
        s = re.sub(r"^(?:version\s*|v)", "", s, flags=re.I)
        if re.match(r"\d{4}-\d{2}-\d{2}", s):  # una fecha no es una versión
            return None
        m = re.match(r"(\d+(?:\.\d+)*)(.*)$", s)
        if not m:
            return None
        nums = tuple(int(n) for n in m.group(1).split("."))
        rest = m.group(2).strip()
        rest = re.sub(r"\+.*$", "", rest)  # metadatos de compilación
        return Version(text.strip(), nums, rest.strip(" ()"))

    def key(self):
        nums = self.nums + (0,) * (6 - len(self.nums))
        return (nums[:6], 0 if self.pre else 1, self.rest.lower())

    def __eq__(self, other):
        return isinstance(other, Version) and self.key() == other.key()

    def __lt__(self, other):
        return self.key() < other.key()

    def clean(self):
        return re.sub(r"^[vV]", "", self.text)


# ---------------------------------------------------------------- red

def fetch(url, headers=None, retries=1):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == retries:
                return e.code, e.read()
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == retries:
                return 0, str(e).encode()
        time.sleep(3)
    return 0, b""


_last_forum = 0.0


def fetch_forum(url):
    global _last_forum
    wait = FORUM_DELAY - (time.monotonic() - _last_forum)
    if wait > 0:
        time.sleep(wait)
    try:
        return fetch(url)
    finally:
        _last_forum = time.monotonic()


# ---------------------------------------------------------------- foro

TAGS = re.compile(r"<[^>]+>")
ITEM_SPLIT = '<div class="structItem structItem--resource'
# El título puede llevar antes una etiqueta (<a class="labelLink">…Semi-free…</a>): se salta
ITEM_TITLE = re.compile(
    r'<div class="structItem-title">.*?<a href="/forum/resources/[^"/]+\.(\d+)/"[^>]*data-tp-primary[^>]*>'
    r'(.*?)</a>(?:\s*<span class="u-muted">([^<]*)</span>)?',
    re.S,
)
ITEM_UPDATED = re.compile(r'structItem-metaItem--lastUpdate.*?datetime="([^"]+)"', re.S)
PAGE_H1 = re.compile(r'<h1 class="p-title-value">(.*?)</h1>', re.S)
MUTED = re.compile(r'<span class="u-muted">([^<]+)</span>')
PAGE_UPDATED = re.compile(r'<dt>\s*Last update\s*</dt>\s*<dd>.*?datetime="([^"]+)"', re.S)


def plain(s):
    return " ".join(html.unescape(TAGS.sub("", s or "")).split())


def iso_date(dt):
    try:
        return datetime.fromisoformat(dt).astimezone(timezone.utc).strftime("%Y-%m-%d")
    except ValueError:
        return None


def parse_forum_list(body):
    """[{id, title, version, updated}] de una página de la lista."""
    items = []
    for part in body.split(ITEM_SPLIT)[1:]:
        t = ITEM_TITLE.search(part)
        if not t:
            continue
        u = ITEM_UPDATED.search(part)
        items.append({
            "id": t.group(1),
            "title": plain(t.group(2)),
            "version": plain(t.group(3)),
            "updated": u.group(1) if u else None,
        })
    return items


def parse_forum_page(body):
    """(versión, fecha) de la página de un recurso. Versión "" si la página no publica una; None si no se pudo leer."""
    m = PAGE_H1.search(body)
    if not m:
        return None, None
    v = MUTED.search(m.group(1))
    u = PAGE_UPDATED.search(body)
    return (v.group(1).strip() if v else ""), (iso_date(u.group(1)) if u else None)


def read_forum_list(max_pages, since):
    """Lista por última actualización hasta llegar a fechas anteriores a `since` (o una página)."""
    seen = {}
    for page in range(1, max_pages + 1):
        status, body = fetch_forum(FORUM_LIST.format(page))
        if status != 200:
            raise Alarm(f"lista del foro, página {page}: HTTP {status}")
        items = parse_forum_list(body.decode("utf-8", "replace"))
        if not items:
            raise Alarm(f"lista del foro, página {page}: sin plugins (¿cambió el HTML?)")
        for it in items:
            seen.setdefault(it["id"], it)
        oldest = min((it["updated"] for it in items if it["updated"]), default=None)
        if since is None or oldest is None or oldest < since:
            break
    return seen


# ---------------------------------------------------------------- GitHub

def read_github(repo, token):
    """(stable, beta) como dicts {version, date, assets} o None; levanta RuntimeError si falla."""
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    status, body = fetch(f"https://api.github.com/repos/{repo}/releases?per_page=30", headers)
    if status != 200:
        raise RuntimeError(f"GitHub {repo}: HTTP {status}")
    best = {False: None, True: None}
    for rel in json.loads(body):
        if rel.get("draft"):
            continue
        v = Version.parse(rel.get("tag_name")) or Version.parse(rel.get("name"))
        if not v:
            continue
        pre = bool(rel.get("prerelease")) or v.pre
        cur = best[pre]
        if cur is None or cur[0] < v:
            best[pre] = (v, rel)

    def pack(item):
        if not item:
            return None
        v, rel = item
        return {
            "version": v.clean(),
            "date": (rel.get("published_at") or "")[:10] or None,
            "assets": [
                {"name": a["name"], "url": a["browser_download_url"], "size": a.get("size")}
                for a in rel.get("assets", [])
            ],
        }

    stable, beta = best[False], best[True]
    if beta and stable and not stable[0] < beta[0]:
        beta = None
    return pack(stable), pack(beta)


# ---------------------------------------------------------------- reglas

class Alarm(Exception):
    pass


def forum_id(entry):
    m = re.search(r"\.(\d+)/?$", entry.get("forum", ""))
    return m.group(1) if m else None


def url_allowed(url, entry):
    """Regla de origen (SPEC.md, sección 9, punto 8)."""
    repo, fid = entry.get("repo"), forum_id(entry)
    if repo and (
        url.startswith(f"https://github.com/{repo}/releases/download/")
        or url.startswith(f"https://api.github.com/repos/{repo}/releases/assets/")
    ):
        return True
    return bool(fid) and url == f"{FORUM}resources/{fid}/download"


def validate(cat, sources):
    problems = []
    if cat.get("schema") != SCHEMA:
        problems.append("schema")
    if not isinstance(cat.get("generated"), str):
        problems.append("generated")
    if "retire" not in cat:
        problems.append("retire")
    for key, e in cat.get("plugins", {}).items():
        if key not in sources:
            problems.append(f"{key}: no está en sources.json")
            continue
        for f, t in (("name", str), ("modules", list), ("errors", list), ("seen", dict)):
            if not isinstance(e.get(f), t):
                problems.append(f"{key}: {f}")
        for channel in ("stable", "beta"):
            c = e.get(channel)
            if c is None:
                continue
            if not isinstance(c.get("version"), str) or not Version.parse(c["version"]):
                problems.append(f"{key}.{channel}: versión")
            for a in c.get("assets", []):
                if not url_allowed(a.get("url", ""), sources[key]):
                    problems.append(f"{key}.{channel}: URL fuera de la regla de origen: {a.get('url')}")
    return problems


# ---------------------------------------------------------------- armado

def combine(entry, fid, forum_seen, github_stable, github_beta, prev):
    """Arma stable/beta y 'from' con las versiones vistas en cada fuente."""
    cands = []
    if forum_seen.get("version"):
        v = Version.parse(forum_seen["version"])
        if v and not v.pre:
            cands.append(("forum", v))
    if github_stable:
        cands.append(("github", Version.parse(github_stable["version"])))
    stable = None
    if cands:
        top = max(v for _, v in cands)
        frm = sorted(src for src, v in cands if v == top)
        if github_stable and Version.parse(github_stable["version"]) == top:
            stable = dict(github_stable, **{"from": frm})
        else:
            prev_stable = (prev or {}).get("stable") or {}
            date = forum_seen.get("date")
            if not date and Version.parse(prev_stable.get("version")) == top:
                date = prev_stable.get("date")
            assets = [{"name": "forum", "url": f"{FORUM}resources/{fid}/download", "size": None}] if fid else []
            stable = {"version": top.clean(), "date": date, "from": frm, "assets": assets}
    beta = None
    if github_beta and (not stable or Version.parse(stable["version"]) < Version.parse(github_beta["version"])):
        beta = dict(github_beta, **{"from": ["github"]})
    return stable, beta


def build(sources, previous, max_pages, token, now):
    prev_plugins = (previous or {}).get("plugins", {})
    since = None
    if previous and previous.get("generated"):
        since = previous["generated"][:10]  # la lista se lee hasta el día de la corrida anterior

    forum_list = read_forum_list(max_pages, since)
    slot = now.hour * SLOTS // 24
    plugins = {}
    for key, entry in sources.items():
        prev = prev_plugins.get(key, {})
        prev_seen = prev.get("seen", {})
        errors = []
        fid = forum_id(entry)

        forum_seen = {}
        if fid:
            item = forum_list.get(fid)
            if item and item["version"]:
                forum_seen = {"version": item["version"], "date": iso_date(item["updated"]) if item["updated"] else None}
            elif not prev_seen.get("forum") or int(fid) % SLOTS == slot:
                status, body = fetch_forum(entry["forum"])
                version, date = parse_forum_page(body.decode("utf-8", "replace")) if status == 200 else (None, None)
                if version:
                    forum_seen = {"version": version, "date": date}
                elif version is None:  # "" = el autor no pone versión en el foro: no es un error
                    errors.append(f"foro: HTTP {status}" if status != 200 else "foro: no se reconoce la página")
            if not forum_seen and prev_seen.get("forum"):
                forum_seen = {"version": prev_seen["forum"], "date": prev_seen.get("forumDate")}

        github_stable = github_beta = None
        if entry.get("repo"):
            try:
                github_stable, github_beta = read_github(entry["repo"], token)
                # Un repo renombrado o mudado da URLs de otro dueño: no se publican (regla de origen)
                for g in (github_stable, github_beta):
                    if not g:
                        continue
                    bad = [a["url"] for a in g["assets"] if not url_allowed(a["url"], entry)]
                    if bad:
                        errors.append(f"GitHub: descargas fuera de {entry['repo']} (¿repo mudado?): {bad[0]}")
                        g["assets"] = [a for a in g["assets"] if url_allowed(a["url"], entry)]
            except RuntimeError as e:
                errors.append(str(e))
                # se conserva lo anterior que vino de GitHub
                for ch in ("stable", "beta"):
                    c = prev.get(ch)
                    if c and "github" in c.get("from", []):
                        g = {k: c[k] for k in ("version", "date", "assets")}
                        if ch == "stable":
                            github_stable = g
                        else:
                            github_beta = g

        stable, beta = combine(entry, fid, forum_seen, github_stable, github_beta, prev)
        seen = {}
        if forum_seen.get("version"):
            seen["forum"] = forum_seen["version"]
            if forum_seen.get("date"):
                seen["forumDate"] = forum_seen["date"]
        if github_stable:
            seen["github"] = github_stable["version"]
        if github_beta:
            seen["githubBeta"] = github_beta["version"]

        out = {"name": entry["name"]}
        for f in ("forum", "repo"):
            if entry.get(f):
                out[f] = entry[f]
        out["modules"] = entry.get("modules", [])
        out["modulesFrom"] = "manual"
        out["checked"] = now.strftime("%Y-%m-%dT%H:%M:%SZ") if not errors else prev.get("checked")
        out["stable"] = stable
        out["beta"] = beta
        out["seen"] = seen
        out["errors"] = errors
        plugins[key] = out

    return {
        "schema": SCHEMA,
        "generated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retire": None,
        "plugins": plugins,
    }


def comparable(cat):
    """El catálogo sin las horas de la corrida: para saber si algo cambió de verdad."""
    if not cat:
        return None
    return {k: {f: v for f, v in e.items() if f != "checked"} for k, e in cat.get("plugins", {}).items()}


def changes(prev, cat):
    old = (prev or {}).get("plugins", {})
    lines = []
    for key, e in cat["plugins"].items():
        for ch in ("stable", "beta"):
            a = ((old.get(key) or {}).get(ch) or {}).get("version")
            b = (e.get(ch) or {}).get("version")
            if a != b:
                lines.append(f"{e['name']} ({ch}): {a or '-'} → {b or '-'}")
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--max-pages", type=int, default=5)
    args = ap.parse_args()

    sources = json.load(open(args.sources, encoding="utf-8"))
    previous = None
    if args.previous and os.path.exists(args.previous):
        previous = json.load(open(args.previous, encoding="utf-8"))

    now = datetime.now(timezone.utc)
    try:
        cat = build(sources, previous, args.max_pages, os.environ.get("GITHUB_TOKEN", ""), now)
        problems = validate(cat, sources)
        if problems:
            raise Alarm("validación:\n  " + "\n  ".join(problems))
        with_version = sum(1 for e in cat["plugins"].values() if e["stable"])
        if previous:
            before = sum(1 for e in previous.get("plugins", {}).values() if e.get("stable"))
            if before and with_version < before * MIN_KEEP:
                raise Alarm(f"entradas con versión cayeron de {before} a {with_version}")
    except Alarm as e:
        print(f"ALARMA: {e}", file=sys.stderr)
        return 1

    changed = comparable(cat) != comparable(previous)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
        f.write("\n")

    diff = changes(previous, cat)
    errs = [f"{e['name']}: {'; '.join(e['errors'])}" for e in cat["plugins"].values() if e["errors"]]
    print(f"{len(cat['plugins'])} entradas, {with_version} con versión estable, {len(errs)} con errores")
    for line in diff:
        print("  " + line)
    for line in errs:
        print("  ! " + line)

    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"changed={'true' if changed else 'false'}\n")
            f.write(f"count={len(diff)}\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"### Catálogo: {with_version}/{len(cat['plugins'])} con versión\n\n")
            f.write("\n".join(f"- {line}" for line in diff) or "Sin cambios de versión.")
            if errs:
                f.write("\n\n**Errores**\n\n" + "\n".join(f"- {line}" for line in errs))
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
