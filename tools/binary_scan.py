"""H2: módulos, OBS mínimo y Qt desde el artefacto de Windows de un release (SPEC.md, sección 11).

Nunca ejecuta nada de lo descargado: lee las DLL como bytes (tabla PE) y abre los instaladores
con 7z (NSIS, MSI), innoextract (Inno Setup) o msiextract (MSI), que solo extraen.
"""

import os
import re
import shutil
import struct
import subprocess
import tempfile
import urllib.request
import zipfile

# Sube cuando cambia cómo se lee un artefacto
SCAN_VERSION = 4
# Subir SCAN_VERSION vuelve a revisar solo lo que tuvo error; lo revisado con una versión menor que
# FULL_SCAN se revisa todo de nuevo (subirla solo si cambia cómo se lee lo que ya salía bien)
FULL_SCAN = 2
MAX_ASSET = 400 * 1024 * 1024  # no se baja nada más grande
MAX_DLL = 200 * 1024 * 1024
MACHINE_X64 = 0x8664
MACHINE_ARM64 = 0xAA64  # mismo nombre de módulo; un instalador puede traer las dos con la misma ruta

WINDOWS = re.compile(r"win(dows)?|msvc|\.exe$|\.msi$|\.dll$", re.I)
NOT_WINDOWS = re.compile(r"mac|osx|darwin|linux|ubuntu|debian|fedora|flatpak|\.deb$|\.pkg$|\.dmg$|\.so$|\.tar"
                         r"|arm64|aarch64|x86(?!_64)|32-?bit|win32|i[36]86", re.I)
JUNK = re.compile(r"debug|symbols|\bpdb\b|source[-_ .]?code|[-_.]src[-_.]|\.sha\d*$|\.sig$|\.asc$", re.I)
KINDS = (".zip", ".exe", ".msi", ".7z", ".dll")
# Núcleo de OBS 33 (Program Files\obs-studio\core) y los que ya no vienen: un OBS portátil dentro de
# un paquete (Aitum Stream Suite) no hace a esos módulos suyos
CORE_MODULES = {
    "aja", "aja-output-ui", "asio-output-ui", "coreaudio-encoder", "decklink", "decklink-captions",
    "decklink-output-ui", "frontend-tools", "image-source", "nv-filters", "obs-browser", "obs-ffmpeg",
    "obs-filters", "obs-nvenc", "obs-outputs", "obs-qsv11", "obs-text", "obs-transitions", "obs-vst",
    "obs-vst3", "obs-webrtc", "obs-websocket", "obs-x264", "rtmp-services", "text-freetype2", "vlc-video",
    "win-asio", "win-capture", "win-dshow", "win-wasapi", "enc-amf", "win-mf", "obs-libfdk",
}


# ---------------------------------------------------------------- elegir y bajar

def windows_assets(assets):
    """Candidatos de Windows x64, del más probable al menos. Prefiere lo que dice "windows" (o
    "portable", que solo se publica para Windows) y .zip antes que instalador: un instalador puede
    venir en un formato que los extractores no leen (Inno Setup 6.3+ con innoextract 1.9)."""
    ranked = []
    for a in assets:
        low = a.get("name", "").lower()
        ext = os.path.splitext(low)[1]
        if ext not in KINDS or JUNK.search(low) or NOT_WINDOWS.search(low.replace("x86_64", "x64")):
            continue
        if (a.get("size") or 0) > MAX_ASSET:
            continue
        tagged = WINDOWS.search(low) or "portable" in low
        ranked.append(((0 if tagged else 1, KINDS.index(ext), 0 if "64" in low else 1, "portable" not in low), a))
    ranked.sort(key=lambda r: r[0])  # estable: a igual rango, el orden del release
    return [a for _, a in ranked]

def pick_windows_asset(assets):
    """El artefacto de Windows x64 más probable, o None."""
    found = windows_assets(assets)
    return found[0] if found else None

def download(url, dest, user_agent):
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        total = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_ASSET:
                raise RuntimeError("artefacto demasiado grande")
            f.write(chunk)
    return total


# ---------------------------------------------------------------- PE

def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def inspect_pe(data):
    """{machine, exports, imports, minObs} de una DLL, o None si no es PE.
    minObs sale de obs_module_ver, que en todos los plugins compila a `mov eax, imm32; ret`
    (B8 imm32 C3) con LIBOBS_API_VER = mayor<<24 | menor<<16 | parche."""
    try:
        if data[:2] != b"MZ":
            return None
        pe = _u32(data, 0x3C)
        if data[pe:pe + 4] != b"PE\0\0":
            return None
        coff = pe + 4
        machine, nsec = _u16(data, coff), _u16(data, coff + 2)
        opt_size = _u16(data, coff + 16)
        opt = coff + 20
        magic = _u16(data, opt)
        dirs = opt + (112 if magic == 0x20B else 96)
        sections = []
        sec = opt + opt_size
        for i in range(nsec):
            s = sec + 40 * i
            vsize, vaddr, rsize, raw = _u32(data, s + 8), _u32(data, s + 12), _u32(data, s + 16), _u32(data, s + 20)
            sections.append((vaddr, max(vsize, rsize), raw))

        def off(rva):
            for vaddr, size, raw in sections:
                if vaddr <= rva < vaddr + size:
                    return rva - vaddr + raw
            return None

        def cstr(o):
            end = data.index(b"\0", o)
            return data[o:end].decode("ascii", "replace")

        exports = {}
        exp_rva = _u32(data, dirs)
        if exp_rva and off(exp_rva) is not None:
            e = off(exp_rva)
            nnames, funcs, names, ords = _u32(data, e + 24), _u32(data, e + 28), _u32(data, e + 32), _u32(data, e + 36)
            for i in range(min(nnames, 100000)):
                name = cstr(off(_u32(data, off(names) + 4 * i)))
                ordinal = _u16(data, off(ords) + 2 * i)
                exports[name] = _u32(data, off(funcs) + 4 * ordinal)

        imports = []
        imp_rva = _u32(data, dirs + 8)
        if imp_rva and off(imp_rva) is not None:
            d = off(imp_rva)
            while len(imports) < 1000:
                name_rva = _u32(data, d + 12)
                if not name_rva:
                    break
                imports.append(cstr(off(name_rva)))
                d += 20

        min_obs = None
        if "obs_module_ver" in exports and off(exports["obs_module_ver"]) is not None:
            o = off(exports["obs_module_ver"])
            if data[o] == 0xB8 and data[o + 5] == 0xC3:
                ver = _u32(data, o + 1)
                min_obs = f"{ver >> 24}.{(ver >> 16) & 0xFF}.{ver & 0xFFFF}"
        return {"machine": machine, "exports": set(exports), "imports": imports, "minObs": min_obs}
    except (struct.error, ValueError, IndexError, TypeError):
        return None


def qt_major(imports):
    for name in imports:
        m = re.match(r"qt(\d)core", name.lower())
        if m:
            return int(m.group(1))
    return None


# ---------------------------------------------------------------- archivos

def _dlls_from_zip(path):
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.filename.lower().endswith(".dll") and 0 < info.file_size <= MAX_DLL:
                yield info.filename, z.read(info)


def _dlls_from_dir(root):
    for base, _, files in os.walk(root):
        for f in files:
            if f.lower().endswith(".dll"):
                p = os.path.join(base, f)
                if os.path.getsize(p) <= MAX_DLL:
                    with open(p, "rb") as fh:
                        yield os.path.relpath(p, root), fh.read()


class NoPlugin(RuntimeError):
    """El artefacto se leyó bien y no trae un plugin de OBS para Windows x64 (de Linux, un programa
    aparte, una carpeta de compilación): es un resultado, no una falla que atender."""


INSTALLERS = ("Inno Setup", "NSIS", "MSI")
PROGRAMS = ("PyInstaller", ".NET")

def installer_kind(path):
    """Qué es un .exe por sus firmas, sin ejecutarlo: "Inno Setup 6.7.0", "NSIS", "PyInstaller", ".NET" o None.
    En un Inno se dice la versión: innoextract 1.9 no lee los formatos de 6.3 en adelante."""
    with open(path, "rb") as fh:
        data = fh.read(MAX_ASSET)
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "MSI"
    m = re.search(rb"Inno Setup Setup Data \(([\d.]+)", data)
    if m:
        return "Inno Setup " + m.group(1).decode()
    if b"Inno Setup" in data:
        return "Inno Setup"
    if b"Nullsoft" in data:
        return "NSIS"
    if b"PyInstaller" in data or b"_MEIPASS" in data:
        return "PyInstaller"
    if b"mscoree.dll" in data:
        return ".NET"
    return None


def _extract(path, dest):
    """Abre un instalador sin ejecutarlo. Devuelve el nombre de la herramienta que sirvió, o None."""
    low = path.lower()
    tries = []
    if low.endswith(".msi") and shutil.which("msiextract"):
        tries.append(("msiextract", ["msiextract", "-C", dest, path]))
    # tools/inno-dlls (innospect, Inno Setup hasta 7.x) antes que innoextract 1.9 (hasta 6.2)
    inno_dlls = os.environ.get("INNO_DLLS") or shutil.which("inno-dlls")
    if inno_dlls and not low.endswith(".msi"):
        tries.append(("innospect", [inno_dlls, path, dest]))
    if shutil.which("innoextract"):
        tries.append(("innoextract", ["innoextract", "-s", "-d", dest, path]))
    seven = shutil.which("7z") or shutil.which("7za")
    if seven and not low.endswith(".msi"):  # en un MSI, 7z da nombres internos (CM_FP_…), no los reales
        tries.append(("7z", [seven, "x", "-y", f"-o{dest}", path]))
    # Los extractores leen binarios ajenos: sin tokens en su entorno
    env = {k: v for k, v in os.environ.items() if "TOKEN" not in k.upper()}
    for tool, cmd in tries:
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600, env=env)
        if r.returncode == 0 and any(f.lower().endswith(".dll") for _, _, fs in os.walk(dest) for f in fs):
            return tool
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest, exist_ok=True)
    return None


def scan(path, depth=0):
    """Plugins de OBS x64 dentro de un .zip/.exe/.msi/.7z: {modules, minObs, qt, via} o levanta RuntimeError.
    Un .zip sin DLL que trae un instalador o un .zip adentro se abre un nivel más."""
    low = path.lower()
    with tempfile.TemporaryDirectory() as tmp:
        if low.endswith(".dll"):
            with open(path, "rb") as fh:
                dlls, via = [(os.path.basename(path), fh.read())], "dll"
        elif low.endswith(".zip"):
            try:
                dlls, via = list(_dlls_from_zip(path)), "zip"
            except zipfile.BadZipFile:
                raise RuntimeError("zip dañado")
            if not dlls and depth == 0:
                with zipfile.ZipFile(path) as z:
                    inner = [i for i in z.infolist() if i.filename.lower().endswith((".exe", ".msi", ".zip"))
                             and 0 < i.file_size <= MAX_ASSET]
                    inner.sort(key=lambda i: KINDS.index(os.path.splitext(i.filename.lower())[1]))
                    for i in inner:
                        target = os.path.join(tmp, "inner" + os.path.splitext(i.filename)[1].lower())
                        with z.open(i) as src, open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        # Un .exe que no es instalador (el programa mismo, o CompilerIdC.exe de una carpeta
                        # de compilación de CMake) no se abre: no es el empaque del plugin
                        if target.endswith(".exe") and not (installer_kind(target) or "").startswith(INSTALLERS) \
                                and not re.search(r"setup|install", os.path.basename(i.filename), re.I):
                            os.remove(target)
                            continue
                        r = scan(target, depth + 1)
                        r["via"] = "zip+" + r["via"]
                        return r
        else:
            via = _extract(path, tmp)
            if not via:
                kind = installer_kind(path)
                if kind in PROGRAMS:
                    raise NoPlugin(f"programa aparte, no instalador ({kind})")
                raise RuntimeError(f"no se pudo abrir el instalador ({kind or 'tipo desconocido'})")
            dlls = list(_dlls_from_dir(tmp))
        modules, min_obs, qt = [], [], []
        for name, data in dlls:
            norm = name.replace("\\", "/").lower()
            if "/32bit/" in norm or "/x86/" in norm:
                continue
            info = inspect_pe(data)
            if not info or info["machine"] not in (MACHINE_X64, MACHINE_ARM64) or "obs_module_load" not in info["exports"]:
                continue
            module = os.path.splitext(os.path.basename(name.replace("\\", "/")))[0]
            if module.lower() in CORE_MODULES:
                continue
            if module not in modules:
                modules.append(module)
            if info["minObs"]:
                min_obs.append(info["minObs"])
            q = qt_major(info["imports"])
            if q:
                qt.append(q)
        if not modules:
            raise NoPlugin(f"sin plugins x64 de OBS ({via}, {len(dlls)} DLL)")
        key = lambda v: tuple(int(x) for x in v.split("."))
        return {
            "modules": sorted(modules),
            "minObs": max(min_obs, key=key) if min_obs else None,
            "qt": max(qt) if qt else None,
            "via": via,
        }
