"""Genera v1/catalog.json: toda la categoría de plugins del foro de OBS más data/sources.json
(SPEC.md, secciones 6, 7 y 7b).

Uso: python -I tools/build_catalog.py --sources data/sources.json --out out/v1/catalog.json
     [--previous out/v1/catalog.json]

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

# Con -I (modo aislado) el directorio del script no entra en sys.path: binary_scan está al lado
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SCHEMA = "1.2"
UA = "schnusky-plugin-catalog/1.2 (+https://github.com/hjmeneses/schnusky-plugin-catalog)"
FORUM = "https://obsproject.com/forum/"
FORUM_LIST = FORUM + "plugins/?order=last_update&page={}"
FORUM_DELAY = 1.0  # s entre peticiones al foro
MAX_LIST_PAGES = 40  # tope de seguridad (hoy son 17)
MAX_BUNDLE = 6  # más módulos que esto en un artefacto = paquete de varios plugins: no se asignan
MAX_TRIES = 3  # artefactos que se prueban por versión si el primero falla o no trae módulos
MIN_KEEP = 0.8  # alarma si las entradas con versión caen más del 20 %
SLOTS = 4  # corridas por día: lo que se revisa "una vez al día" se reparte entre ellas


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
    r'<div class="structItem-title">.*?<a href="(/forum/resources/[^"/]+\.(\d+)/)"[^>]*data-tp-primary[^>]*>'
    r'(.*?)</a>(?:\s*<span class="u-muted">([^<]*)</span>)?',
    re.S,
)
ITEM_UPDATED = re.compile(r'structItem-metaItem--lastUpdate.*?datetime="([^"]+)"', re.S)
ITEM_STARTED = re.compile(r'structItem-startDate.*?datetime="([^"]+)"', re.S)
ITEM_AUTHOR = re.compile(r'data-author="([^"]*)"')
ITEM_TAGLINE = re.compile(r'<div class="structItem-resourceTagLine">(.*?)</div>', re.S)
LAST_PAGE = re.compile(r"[?&]page=(\d+)")
PAGE_H1 = re.compile(r'<h1 class="p-title-value">(.*?)</h1>', re.S)
MUTED = re.compile(r'<span class="u-muted">([^<]+)</span>')
PAGE_PAIR = re.compile(r"<dt>\s*([^<]+?)\s*</dt>\s*<dd>(.*?)</dd>", re.S)
GITHUB_REPO = re.compile(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/?#].*)?$")


def plain(s):
    return " ".join(html.unescape(TAGS.sub("", s or "")).split())


def iso_date(dt):
    try:
        return datetime.fromisoformat(dt).astimezone(timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def parse_forum_list(body):
    """[{id, url, title, version, updated, published, author, tagline}] de una página de la lista."""
    items = []
    for part in body.split(ITEM_SPLIT)[1:]:
        t = ITEM_TITLE.search(part)
        if not t:
            continue
        u, s = ITEM_UPDATED.search(part), ITEM_STARTED.search(part)
        a, g = ITEM_AUTHOR.search(part), ITEM_TAGLINE.search(part)
        items.append({
            "id": t.group(2),
            "url": "https://obsproject.com" + t.group(1),
            "title": plain(t.group(3)),
            "version": plain(t.group(4)),
            "updated": iso_date(u.group(1)) if u else None,
            "published": iso_date(s.group(1)) if s else None,
            "author": plain(a.group(1)) if a else "",
            "tagline": plain(g.group(1)) if g else "",
        })
    return items


def github_repo(url):
    m = GITHUB_REPO.match((url or "").strip())
    if not m or m.group(1).lower() in ("orgs", "users", "sponsors", "topics"):
        return None
    return f"{m.group(1)}/{m.group(2)}"


def parse_forum_page(body):
    """Datos de la página de un recurso, o None si no se reconoce.
    version = "" si el autor no la publica en el título."""
    m = PAGE_H1.search(body)
    if not m:
        return None
    v = MUTED.search(m.group(1))
    info = {"version": v.group(1).strip() if v else "", "updated": None, "platforms": [], "minObsText": "", "repo": None}
    for key, value in PAGE_PAIR.findall(body):
        if key == "Last update":
            d = re.search(r'datetime="([^"]+)"', value)
            info["updated"] = iso_date(d.group(1)) if d else None
        elif key == "Supported Platforms":
            info["platforms"] = [plain(li) for li in re.findall(r"<li>(.*?)</li>", value, re.S)]
        elif key == "Minimum OBS Studio Version":
            info["minObsText"] = plain(value)
        elif key == "Source Code URL":
            href = re.search(r'href="([^"]+)"', value)
            info["repo"] = github_repo(html.unescape(href.group(1)) if href else plain(value))
    return info


def read_forum_list():
    """Toda la lista por última actualización: {id: item}. Son ~17 páginas, 17 peticiones."""
    seen, last = {}, 1
    page = 1
    while page <= min(last, MAX_LIST_PAGES):
        status, body = fetch_forum(FORUM_LIST.format(page))
        if status != 200:
            raise Alarm(f"lista del foro, página {page}: HTTP {status}")
        text = body.decode("utf-8", "replace")
        items = parse_forum_list(text)
        if not items:
            raise Alarm(f"lista del foro, página {page}: sin plugins (¿cambió el HTML?)")
        if page == 1:
            last = max((int(n) for n in LAST_PAGE.findall(text)), default=1)
        for it in items:
            seen.setdefault(it["id"], it)
        page += 1
    return seen


# ---------------------------------------------------------------- GitHub

def read_github(repo, token):
    """(stable, beta, bare): stable y beta como dicts {version, date, assets} o None; bare, la versión más alta
    de un release sin archivos o None. Levanta RuntimeError si falla.

    Un release sin archivos no cuenta: es una etiqueta con notas, no algo que se pueda instalar (exeldro publica
    los binarios en el foro; obs-gradient-source 0.3.3 solo existe así). Se anota en bare para que se vea."""
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    status, body = fetch(f"https://api.github.com/repos/{repo}/releases?per_page=30", headers)
    if status != 200:
        raise RuntimeError(f"GitHub {repo}: HTTP {status}")
    best = {False: None, True: None}
    bare = None
    for rel in json.loads(body):
        if rel.get("draft"):
            continue
        v = Version.parse(rel.get("tag_name")) or Version.parse(rel.get("name"))
        if not v:
            continue
        if not rel.get("assets"):
            bare = v if bare is None or bare < v else bare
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
    if bare and stable and not stable[0] < bare:
        bare = None  # ya hay una más nueva o igual con archivos: no hay nada que contar
    return pack(stable), pack(beta), bare.clean() if bare else None


def canonical_repo(repo, token):
    """Nombre actual de un repo renombrado o transferido (GitHub redirige el viejo), o None."""
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    status, body = fetch(f"https://api.github.com/repos/{repo}", headers)
    if status != 200:
        return None
    return json.loads(body).get("full_name")


def previous_github(prev):
    """Lo que la corrida anterior sacó de GitHub, para reusarlo sin consultar. Lo que vino de un release sin
    archivos (catálogos de antes de esa regla) no se reusa."""
    out = []
    for ch in ("stable", "beta"):
        c = prev.get(ch)
        ok = c and "github" in c.get("from", []) and c.get("assets")
        out.append({k: c[k] for k in ("version", "date", "assets")} if ok else None)
    out.append(prev.get("seen", {}).get("githubNoFiles"))
    return tuple(out)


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


def validate(cat):
    problems = []
    if cat.get("schema") != SCHEMA:
        problems.append("schema")
    if not isinstance(cat.get("generated"), str):
        problems.append("generated")
    if "retire" not in cat:
        problems.append("retire")
    for key, e in cat.get("plugins", {}).items():
        if not re.match(r"^(forum:\d+|github:[^/\s]+/[^/\s]+)$", key):
            problems.append(f"{key}: llave")
        for f, t in (("name", str), ("modules", list), ("errors", list), ("seen", dict)):
            if not isinstance(e.get(f), t):
                problems.append(f"{key}: {f}")
        if e.get("repo") and e.get("repoFrom") not in ("manual", "forum"):
            problems.append(f"{key}: repoFrom")
        if e.get("modulesFrom") not in ("manual", "binary"):
            problems.append(f"{key}: modulesFrom")
        if "qt" in e and e["qt"] not in (5, 6):
            problems.append(f"{key}: qt")
        if "minObs" in e and not re.match(r"^\d+\.\d+\.\d+$", str(e["minObs"])):
            problems.append(f"{key}: minObs")
        for channel in ("stable", "beta"):
            c = e.get(channel)
            if c is None:
                continue
            if not isinstance(c.get("version"), str) or not Version.parse(c["version"]):
                problems.append(f"{key}.{channel}: versión")
            for a in c.get("assets", []):
                if not url_allowed(a.get("url", ""), e):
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


def merge_entries(sources, forum_list):
    """Entradas automáticas del foro + correcciones de sources.json (SPEC.md, sección 7b).
    Devuelve {llave: entrada} con 'curated' = está en sources.json."""
    entries = {}
    for fid, it in forum_list.items():
        entries[f"forum:{fid}"] = {"name": it["title"], "forum": it["url"], "modules": [], "curated": False}
    for key, s in sources.items():
        if s.get("skip"):
            entries.pop(key, None)
            continue
        e = entries.setdefault(key, {"modules": [], "curated": True})
        e["curated"] = True
        for f in ("name", "forum", "repo"):
            if s.get(f):
                e[f] = s[f]
        e.setdefault("name", key)
        if s.get("modules"):
            e["modules"] = sorted(s["modules"])
        if s.get("repo"):
            e["repoFrom"] = "manual"
    return entries


def build(sources, previous, token, now):
    prev_plugins = (previous or {}).get("plugins", {})
    forum_list = read_forum_list()
    entries = merge_entries(sources, forum_list)
    slot = now.hour * SLOTS // 24
    # Pasada 1: foro. Hace falta antes de GitHub para saber qué repos declaran varios plugins
    state = {}
    for key, entry in entries.items():
        prev = prev_plugins.get(key, {})
        prev_seen = prev.get("seen", {})
        errors = []
        fid = forum_id(entry)
        item = forum_list.get(fid) if fid else None
        daily = int(re.sub(r"\D", "", key)[-6:] or 0) % SLOTS == slot if fid else True

        # La versión viene de la lista; la página solo si el plugin es nuevo o cambió
        forum_seen, page = {}, None
        if item and item["version"]:
            forum_seen = {"version": item["version"], "date": item["updated"]}
        if fid:
            listed_version = item["version"] if item else None
            page_stale = prev_seen.get("forumPage") != (listed_version or prev_seen.get("forumPage"))
            need_page = (not prev) or page_stale or (item is None and daily) or "platforms" not in prev
            if need_page:
                status, body = fetch_forum(entry["forum"])
                page = parse_forum_page(body.decode("utf-8", "replace")) if status == 200 else None
                if page is None:
                    errors.append(f"foro: HTTP {status}" if status != 200 else "foro: no se reconoce la página")
                elif not forum_seen and page["version"]:
                    forum_seen = {"version": page["version"], "date": page["updated"]}
            if not forum_seen and prev_seen.get("forum"):
                forum_seen = {"version": prev_seen["forum"], "date": prev_seen.get("forumDate")}
        if page is None and prev and fid:
            page = {"platforms": prev.get("platforms", []), "minObsText": prev.get("minObsText", ""),
                    "repo": prev_seen.get("forumRepo") or (prev.get("repo") if prev.get("repoFrom") == "forum" else None)}
            page_version = prev_seen.get("forumPage")
        else:
            page_version = (forum_seen.get("version") or "") if page else None
        state[key] = (prev, errors, fid, item, daily, forum_seen, page, page_version)

    # Un repo que declaran varios plugins en el foro (un fork de OBS, un repo de varios plugins)
    # no dice la versión de ninguno: no se usa
    declared = {}
    for key, (_, _, _, _, _, _, page, _) in state.items():
        if not entries[key].get("repo") and page and page.get("repo"):
            declared.setdefault(page["repo"].lower(), []).append(key)
    manual_repos = {e["repo"].lower() for e in entries.values() if e.get("repo")}
    # También si ya es el repo (a mano) de otra entrada: el plugin viejo que apunta al repo del nuevo
    shared_forum_repos = {r for r, keys in declared.items() if len(keys) > 1 or r in manual_repos}

    # Pasada 2: repo, GitHub y armado
    plugins = {}
    for key, entry in entries.items():
        prev, errors, fid, item, daily, forum_seen, page, page_version = state[key]
        prev_seen = prev.get("seen", {})
        declared_repo = page.get("repo") if page else None
        repo_shared = False

        repo, repo_from = entry.get("repo"), entry.get("repoFrom")
        if not repo and declared_repo:
            if declared_repo.lower() in shared_forum_repos:
                repo_shared = True  # estado conocido, no un error: queda en seen
            else:
                repo, repo_from = declared_repo, "forum"
                if prev.get("repoFrom") == "forum" and prev_seen.get("forumRepo") == declared_repo and prev.get("repo"):
                    repo = prev["repo"]  # el nombre actual que se resolvió antes (repo renombrado)

        # GitHub: lo curado en cada corrida; lo automático, una vez al día
        github_stable = github_beta = github_bare = None
        if repo:
            if entry["curated"] or daily or not prev or prev.get("repo") != repo:
                try:
                    github_stable, github_beta, github_bare = read_github(repo, token)
                    rule = {"repo": repo, "forum": entry.get("forum", "")}
                    moved = any(not url_allowed(a["url"], rule)
                                for g in (github_stable, github_beta) if g for a in g["assets"])
                    if moved and repo_from == "forum":
                        # El repo que declara el autor en el foro se renombró: se usa el nombre actual
                        current = canonical_repo(repo, token)
                        if current and current != repo:
                            repo, rule["repo"] = current, current
                    # Lo que siga fuera del repo (o un repo de sources.json mudado) no se publica
                    for g in (github_stable, github_beta):
                        if not g:
                            continue
                        bad = [a["url"] for a in g["assets"] if not url_allowed(a["url"], rule)]
                        if bad:
                            errors.append(f"GitHub: descargas fuera de {repo} (¿repo mudado? corregir en "
                                          f"sources.json): {bad[0]}")
                            g["assets"] = [a for a in g["assets"] if url_allowed(a["url"], rule)]
                    # Si no quedó ningún archivo, ese release tampoco se puede instalar
                    github_stable, github_beta = (g if g and g["assets"] else None for g in (github_stable, github_beta))
                except RuntimeError as e:
                    errors.append(str(e))
                    github_stable, github_beta, github_bare = previous_github(prev)
            else:
                github_stable, github_beta, github_bare = previous_github(prev)

        stable, beta = combine(entry, fid, forum_seen, github_stable, github_beta, prev)
        seen = {}
        if forum_seen.get("version"):
            seen["forum"] = forum_seen["version"]
            if forum_seen.get("date"):
                seen["forumDate"] = forum_seen["date"]
        if page_version is not None:
            seen["forumPage"] = page_version
        if declared_repo:
            seen["forumRepo"] = declared_repo
        if repo_shared:
            seen["forumRepoShared"] = True  # lo declaran varios plugins: no se usa para versiones
        if github_stable:
            seen["github"] = github_stable["version"]
        if github_beta:
            seen["githubBeta"] = github_beta["version"]
        if github_bare:
            seen["githubNoFiles"] = github_bare  # release más nuevo, pero sin archivos: no cuenta

        out = {"name": entry["name"]}
        if entry.get("forum"):
            out["forum"] = entry["forum"]
        if repo:
            out["repo"] = repo
            out["repoFrom"] = repo_from
        out["modules"] = entry.get("modules", [])
        out["modulesFrom"] = "manual"
        out["curated"] = entry["curated"]
        if item:
            out["author"] = item["author"]
            out["tagline"] = item["tagline"]
            out["published"] = item["published"]
            out["updated"] = item["updated"]
        elif prev:
            for f in ("author", "tagline", "published", "updated"):
                if prev.get(f):
                    out[f] = prev[f]
        if page:
            out["platforms"] = page.get("platforms", [])
            out["minObsText"] = page.get("minObsText", "")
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
        "plugins": dict(sorted(plugins.items(), key=lambda kv: kv[1]["name"].lower())),
    }


def scan_binaries(plugins, prev_plugins, max_downloads, max_seconds):
    """H2: módulos, OBS mínimo y Qt desde el artefacto de Windows de GitHub (SPEC.md, sección 11).
    Un artefacto se revisa una vez por versión; lo que no cabe en esta corrida queda para la siguiente.
    Devuelve avisos para el resumen."""
    import tempfile

    import binary_scan

    # Módulos a mano de cada entrada: un paquete que los trae no se queda con ellos
    claimed = {m.lower(): k for k, e in plugins.items() if e["modulesFrom"] == "manual" for m in e["modules"]}

    def apply(key, e, result):
        apply_binary(e, result, {m for m, owner in claimed.items() if owner != key})

    pending = []
    for key, e in plugins.items():
        prev_bin = prev_plugins.get(key, {}).get("seen", {}).get("binary")
        channel = e["stable"] or e["beta"]
        assets = binary_scan.windows_assets(channel["assets"]) if channel and "github" in channel["from"] else []
        # El sello va con el primer candidato: si cambia cuál va primero, se revisa de nuevo
        stamp = f"{binary_scan.SCAN_VERSION}|{channel['version']}|{assets[0]['name']}" if assets else None
        if prev_bin and (stamp is None or same_scan(prev_bin, stamp, binary_scan.FULL_SCAN)):
            if stamp and prev_bin.get("stamp") != stamp:
                prev_bin = dict(prev_bin, stamp=stamp)  # vale con el escáner nuevo: no se vuelve a bajar
            apply(key, e, prev_bin)  # sin artefacto nuevo: vale lo de antes
        elif assets:
            pending.append((key, e, assets[:MAX_TRIES], stamp, prev_bin))
    # Primero lo que no tiene módulo, y lo actualizado más recientemente
    pending.sort(key=lambda p: p[1].get("updated") or "", reverse=True)
    pending.sort(key=lambda p: bool(p[1]["modules"]))  # estable: conserva lo reciente primero

    notes, start, done, downloads = [], time.monotonic(), 0, 0
    with tempfile.TemporaryDirectory() as tmp:
        for key, e, assets, stamp, prev_bin in pending:
            if downloads >= max_downloads or time.monotonic() - start > max_seconds:
                if prev_bin:
                    apply(key, e, prev_bin)  # se queda lo anterior hasta revisar la versión nueva
                continue
            done += 1
            result = None
            for i, asset in enumerate(assets):
                if i and (downloads >= max_downloads or time.monotonic() - start > max_seconds):
                    break  # sin presupuesto para otro candidato: queda la falla del anterior
                downloads += 1
                r = scan_asset(binary_scan, asset, tmp)
                r["stamp"] = stamp
                if i:
                    r["asset"] = asset["name"]  # no fue el primero: se dice cuál sirvió
                if r.get("modules") or result is None:
                    result = r
                if r.get("modules"):
                    break  # falló o no trajo módulos de OBS: se prueba el siguiente
            apply(key, e, result)
    left = len(pending) - done
    notes.append(f"binarios: {done} revisados en esta corrida ({downloads} descargas), {left} pendientes")
    for e in plugins.values():
        err = (e["seen"].get("binary") or {}).get("error")
        if err:
            notes.append(f"{e['name']}: binario: {err}")
    for e in plugins.values():
        b = e["seen"].get("binary") or {}
        if e["modulesFrom"] == "manual" and e["modules"] and b.get("modules") and \
                sorted(m.lower() for m in b["modules"]) != sorted(m.lower() for m in e["modules"]):
            notes.append(f"{e['name']}: a mano {e['modules']}, en el binario {b['modules']}")
    return notes


def scan_asset(binary_scan, asset, tmp):
    """Baja y revisa un artefacto. Binarios ajenos: cualquier falla queda anotada, no tumba la corrida."""
    path = os.path.join(tmp, re.sub(r"[^\w.-]", "_", asset["name"]))
    try:
        binary_scan.download(asset["url"], path, UA)
        r = binary_scan.scan(path)
        result = {"modules": r["modules"], "via": r["via"]}
        for f in ("minObs", "qt"):
            if r[f]:
                result[f] = r[f]
        return result
    except binary_scan.NoPlugin as ex:
        return {"none": str(ex)[:200]}  # se leyó bien: no hay nada que atender
    except Exception as ex:
        return {"error": str(ex)[:200]}
    finally:
        if os.path.exists(path):
            os.remove(path)


def same_scan(prev_bin, stamp, full_scan):
    """¿Vale lo revisado antes? Mismo sello, o solo subió SCAN_VERSION y antes no hubo error: subir la
    versión vuelve a revisar solo lo que falló. Lo revisado con una versión menor que `full_scan` se
    revisa siempre."""
    old = (prev_bin.get("stamp") or "").split("|", 1)
    new = stamp.split("|", 1)
    if old == new:
        return True
    if len(old) != 2 or old[1] != new[1] or not old[0].isdigit() or int(old[0]) < full_scan:
        return False
    return "error" not in prev_bin


def apply_binary(e, result, taken):
    """Pone lo del binario en la entrada. `taken`: módulos que ya son (a mano) de otras entradas."""
    e["seen"]["binary"] = result
    mods = [m for m in result.get("modules", []) if m.lower() not in taken]
    if mods and not e["modules"] and len(mods) <= MAX_BUNDLE:
        e["modules"] = mods
        e["modulesFrom"] = "binary"
    for f in ("minObs", "qt"):
        if result.get(f):
            e[f] = result[f]


def comparable(cat):
    """El catálogo sin las horas de la corrida: para saber si algo cambió de verdad."""
    if not cat:
        return None
    return {k: {f: v for f, v in e.items() if f != "checked"} for k, e in cat.get("plugins", {}).items()}


def changes(prev, cat):
    old = (prev or {}).get("plugins", {})
    lines = []
    for key, e in cat["plugins"].items():
        if key not in old:
            continue  # las altas se cuentan aparte
        for ch in ("stable", "beta"):
            a = ((old.get(key) or {}).get(ch) or {}).get("version")
            b = (e.get(ch) or {}).get("version")
            if a != b:
                lines.append(f"{e['name']} ({ch}): {a or '-'} → {b or '-'}")
    return lines


def duplicates(cat):
    """Avisos: dos entradas con el mismo repo o el mismo módulo (corregir en sources.json)."""
    by_repo, by_module = {}, {}
    for key, e in cat["plugins"].items():
        if e.get("repo"):
            by_repo.setdefault(e["repo"].lower(), []).append(key)
        for m in e["modules"]:
            by_module.setdefault(m.lower(), []).append(key)
    return [f"repo {r}: {', '.join(k)}" for r, k in by_repo.items() if len(k) > 1] + \
           [f"módulo {m}: {', '.join(k)}" for m, k in by_module.items() if len(k) > 1]


def count_versions(plugins, curated_only=False):
    return sum(1 for e in plugins.values() if e.get("stable") and (e.get("curated", True) or not curated_only))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--max-downloads", type=int, default=40, help="artefactos a revisar por corrida (H2)")
    ap.add_argument("--max-binary-seconds", type=int, default=480)
    args = ap.parse_args()

    sources = json.load(open(args.sources, encoding="utf-8"))
    previous = None
    if args.previous and os.path.exists(args.previous):
        previous = json.load(open(args.previous, encoding="utf-8"))

    now = datetime.now(timezone.utc)
    try:
        cat = build(sources, previous, os.environ.get("GITHUB_TOKEN", ""), now)
        bin_notes = scan_binaries(cat["plugins"], (previous or {}).get("plugins", {}),
                                  args.max_downloads, args.max_binary_seconds)
        problems = validate(cat)
        if problems:
            raise Alarm("validación:\n  " + "\n  ".join(problems))
        if previous:
            old = previous.get("plugins", {})
            for label, only in (("todas", False), ("de sources.json", True)):
                before, after = count_versions(old, only), count_versions(cat["plugins"], only)
                if before and after < before * MIN_KEEP:
                    raise Alarm(f"entradas con versión ({label}) cayeron de {before} a {after}")
    except Alarm as e:
        print(f"ALARMA: {e}", file=sys.stderr)
        return 1

    changed = comparable(cat) != comparable(previous)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    # Con sangría de 1: el historial de la rama data se puede leer, y con gzip pesa casi lo mismo
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
        f.write("\n")

    plugins = cat["plugins"]
    old = (previous or {}).get("plugins", {})
    added = [e["name"] for k, e in plugins.items() if previous and k not in old]
    removed = [e["name"] for k, e in old.items() if k not in plugins]
    diff = changes(previous, cat)
    errs = [f"{e['name']}: {'; '.join(e['errors'])}" for e in plugins.values() if e["errors"]]
    dups = duplicates(cat)
    print(f"{len(plugins)} entradas ({count_versions(plugins, True)} curadas con versión), "
          f"{count_versions(plugins)} con versión estable, {len(errs)} con errores")
    for line in diff:
        print("  " + line)
    for name in added:
        print("  + " + name)
    for name in removed:
        print("  - " + name)
    for line in dups:
        print("  = " + line)
    for line in bin_notes:
        print("  # " + line)
    for line in errs:
        print("  ! " + line)

    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"changed={'true' if changed else 'false'}\n")
            f.write(f"count={len(diff) + len(added) + len(removed)}\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"### Catálogo: {count_versions(plugins)}/{len(plugins)} con versión\n\n")
            f.write("\n".join(f"- {line}" for line in diff) or "Sin cambios de versión.")
            for title, rows in (("Altas", added), ("Bajas", removed), ("Repetidos (corregir en sources.json)", dups), ("Binarios", bin_notes),
                                ("Errores", errs)):
                if rows:
                    f.write(f"\n\n**{title}**\n\n" + "\n".join(f"- {r}" for r in rows))
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
