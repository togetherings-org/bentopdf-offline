#!/usr/bin/env python3
"""Makes our offline build of BentoPDF.

    python3 tools/build.py box

It gets the BentoPDF release in bentopdf.json, applies patches/, builds it with the settings in builds/<name>.json, and
adds what BentoPDF normally loads from the internet (extras.json). The result goes to dist/:

    bentopdf-offline-<name>-<version>/            the build, ready to serve
    bentopdf-offline-<name>-<version>.tar.xz      the same, packed for a release
    SHA256SUMS

Needs Python 3.9 or later, Node 22 or later with npm, git, and xz. No Python packages.
"""
import argparse
import base64
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "https://github.com/togetherings-org/bentopdf-offline"
NPM = "https://registry.npmjs.org"

# Pages about BentoPDF the project, which Simple Mode builds but never links to, and the page for choosing other
# addresses to load tools from (patches/0003).
SITE_PAGES = ["about", "contact", "faq", "hyper-compress", "kura", "licensing", "pdf-converter", "pdf-editor",
              "pdf-merge-split", "pdf-security", "privacy", "terms", "wasm-settings"]
# Files for search engines and web hosts, and what the site's marketing pages used.
SITE_FILES = [".well-known", "CHANGELOG.md", "_headers", "blog", "coherentpdf.browser.min.js", "funding.json",
              "llms.txt", "llms-full.txt", "robots.txt", "simple-index.html", "sitemap.xml",
              "pdfjs-annotation-viewer/pdfjs-annotation-extension-testdata.json"]
# Kept small: these compress well, and a Raspberry Pi shouldn't compress them again for each person. Pages aren't
# here, so that nginx can still add things to them (Faya Spot's toolbar), and they're small.
COMPRESS = {".js", ".mjs", ".css", ".json", ".svg", ".wasm", ".ttf", ".ftl"}
# Leftovers of the source that no page asks for.
UNUSED = {".map", ".mts"}


def say(text):
    print(f"==> {text}", flush=True)


def run(*command, cwd=None, env=None):
    subprocess.run([str(part) for part in command], cwd=cwd, env=env, check=True)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def get_source(release, folder):
    """BentoPDF's release, at exactly the commit in bentopdf.json, without changes."""
    if not (folder / ".git").exists():
        say(f"Getting BentoPDF {release['version']}")
        run("git", "clone", "--quiet", "--depth", "1", "--branch", release["tag"], "-c", "advice.detachedHead=false",
            release["repository"], folder)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=folder, check=True, capture_output=True,
                            text=True).stdout.strip()
    if commit != release["commit"]:
        sys.exit(f"{release['tag']} is now commit {commit}, not {release['commit']} as in bentopdf.json.")
    run("git", "reset", "--quiet", "--hard", commit, cwd=folder)
    run("git", "clean", "--quiet", "-fd", cwd=folder)


def apply_patches(folder):
    for patch in sorted((ROOT / "patches").glob("*.patch")):
        say(f"Applying {patch.name}")
        run("git", "apply", "--whitespace=nowarn", patch, cwd=folder)


def download(address, check, folder):
    """A file from the internet, checked, and kept in the folder for next time."""
    target = folder / hashlib.sha256(address.encode()).hexdigest()[:16]
    if not (target.exists() and check(target.read_bytes())):
        with urllib.request.urlopen(address, timeout=120) as answer:
            data = answer.read()
        if not check(data):
            sys.exit(f"{address} doesn't match its checksum in extras.json.")
        folder.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return target


def get_package(package, folder):
    kind, expected = package["integrity"].split("-", 1)
    short = package["name"].split("/")[-1]
    return download(f"{NPM}/{package['name']}/-/{short}-{package['version']}.tgz",
                    lambda data: base64.b64encode(hashlib.new(kind, data).digest()).decode() == expected, folder)


def add_extras(extras, site, licenses, folder):
    """What BentoPDF would load from the internet, into the build, with each one's license."""
    say("Adding what BentoPDF loads from the internet")
    with ThreadPoolExecutor(6) as pool:
        archives = list(pool.map(lambda package: get_package(package, folder), extras["packages"]))
        fonts = extras["fonts"]["files"]
        font_files = list(pool.map(lambda font: download(
            font["url"], lambda data: hashlib.sha256(data).hexdigest() == font["sha256"], folder), fonts))
    placed = {}
    for package, archive in zip(extras["packages"], archives):
        with tarfile.open(archive) as tar:
            files = {member.name.split("/", 1)[1]: member for member in tar.getmembers() if member.isfile()}
            for wanted, places in package["files"].items():
                names = [name for name in files if name == wanted or (wanted.endswith("/") and name.startswith(wanted))]
                if not names:
                    sys.exit(f"{package['name']} {package['version']} has no {wanted}.")
                for name in names:
                    data = tar.extractfile(files[name]).read()
                    for place in [places] if isinstance(places, str) else places:
                        inside = name[len(wanted):] if wanted.endswith("/") else Path(name).name
                        put(site / (place + inside if place.endswith("/") else place), data, placed)
            for name, member in files.items():
                if re.fullmatch(r"(LICENSE|COPYING)(\.\w+)?", name):
                    target = licenses / f"{package['name'].replace('/', '-').lstrip('@')}.txt"
                    target.write_bytes(tar.extractfile(member).read())
    for font, file in zip(fonts, font_files):
        put(site / font["to"] / font["url"].rsplit("/", 1)[1], file.read_bytes(), placed)


def put(target, data, placed):
    """Writes a file. The same file in two places is stored once (a hard link)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(data).digest()
    if key in placed and len(data) > 100_000:
        os.link(placed[key], target)
    else:
        target.write_bytes(data)
        placed[key] = target


def build_settings(build, extras, version):
    """BentoPDF's own settings (its .env.example and README), pointed at our copies."""
    base = build["base_url"]

    def folder_of(package, file=""):
        place = next(p for p in extras["packages"] if p["name"] == package)["files"]
        return base + next(iter(place.values())) + file

    languages = [p["name"].rsplit("/", 1)[1] for p in extras["packages"] if p["name"].startswith("@tesseract.js-data/")]
    return {
        "BASE_URL": base,
        "SIMPLE_MODE": "true" if build["simple_mode"] else "false",
        "DISABLE_TOOLS": ",".join(build["disabled_tools"]),
        "DISABLE_GITHUB_STARS": "true",
        "COMPRESSION_MODE": "o",
        "VITE_USE_CDN": "false",
        "VITE_WASM_PYMUPDF_URL": folder_of("@bentopdf/pymupdf-wasm").replace("dist/", ""),
        "VITE_WASM_GS_URL": folder_of("@bentopdf/gs-wasm"),
        "VITE_WASM_CPDF_URL": folder_of("coherentpdf"),
        "VITE_TESSERACT_WORKER_URL": folder_of("tesseract.js", "worker.min.js"),
        "VITE_TESSERACT_CORE_URL": folder_of("tesseract.js-core").rstrip("/"),
        "VITE_TESSERACT_LANG_URL": folder_of("@tesseract.js-data/eng").rstrip("/"),
        "VITE_TESSERACT_AVAILABLE_LANGUAGES": ",".join(languages),
        "VITE_OCR_FONT_BASE_URL": base + "fonts/ocr",
        "VITE_EMBEDPDF_FONTS_URL": base + "fonts/editor",
        "VITE_FOOTER_TEXT": f"© 2026 BentoPDF. Offline build {version} by Togetherings, not the official app.",
    }


def languages_of(source):
    return sorted(path.name for path in (source / "public/locales").iterdir() if path.is_dir())


def trim(site, build, languages):
    """Takes out what the build doesn't use."""
    say("Taking out what isn't used")
    for name in SITE_FILES + build["remove"]:
        path = site / name
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    for page in SITE_PAGES + build["disabled_tools"]:
        for folder in [site] + [site / language for language in languages]:
            (folder / f"{page}.html").unlink(missing_ok=True)
    for path in list(site.rglob("*")):
        if path.suffix in UNUSED or path.name.endswith(".d.ts"):
            path.unlink()
    unused_assets(site)


def unused_assets(site):
    """Takes out built files that nothing left asks for, such as the code of the pages taken out."""
    candidates = {path.name: path for folder in ("assets", "images") for path in (site / folder).rglob("*")
                  if path.is_file()}
    # Addresses for search engines and link previews are never loaded.
    ignored = re.compile(rb"<meta[^>]*>|<script type=\"application/ld\+json\".*?</script>", re.DOTALL)
    names = re.compile(rb"[\w.@~-]+\.\w+")
    waiting = [path for path in site.rglob("*") if path.is_file() and path.name not in candidates
               and path.suffix in {".html", ".js", ".mjs", ".css", ".json", ".webmanifest"}]
    kept = set()
    while waiting:
        data = waiting.pop().read_bytes()
        for name in {match.decode() for match in names.findall(ignored.sub(b"", data))}:
            if name in candidates and name not in kept:
                kept.add(name)
                if candidates[name].suffix in {".js", ".css", ".svg"}:
                    waiting.append(candidates[name])
    for name in candidates.keys() - kept:
        candidates[name].unlink()


def add_source(source, site, licenses, build, release, extras, version):
    """The source page: AGPL asks us to offer the source to everyone who uses this, and a box may be offline."""
    say("Adding the source code")
    folder = site / "source"
    name = f"bentopdf-offline-{version}-source.tar.xz"
    # LibreOffice isn't in the build, and the two archives are in it already, unpacked.
    left_out = () if "libreoffice-wasm" not in build["remove"] else ("public/libreoffice-wasm/",)
    left_out += ("bentopdf-airgap-bundle/",)
    with packed_tar(folder / name) as tar:
        for where, repository in (("bentopdf-offline", ROOT), (f"bentopdf-{release['version']}", source)):
            for file in git_files(repository):
                if where == "bentopdf-offline" or not file.startswith(left_out):
                    tar.add(repository / file, f"{where}/{file}", recursive=False, filter=plain)
    shutil.copy(source / "LICENSE", licenses / "bentopdf.txt")
    (licenses / "noto-fonts.txt").write_bytes((licenses / "embedpdf-fonts-latin.txt").read_bytes())
    rows = {}
    for part in extras["packages"]:
        title = "Tesseract's language data" if "js-data/" in part["name"] else \
            "Noto fonts for the PDF editor" if "embedpdf/" in part["name"] else part["name"]
        rows[title] = (part["version"], part["license"], part["source"])
    rows["Noto fonts"] = ("", extras["fonts"]["license"], extras["fonts"]["source"])
    table = "\n".join(
        f"<li>{html.escape(title)} {number} ({license_}): <a href=\"{address}\">{address}</a></li>"
        for title, (number, license_, address) in rows.items())
    licenses_at = build["base_url"] + "source/licenses/"
    page = (ROOT / "files/source.html").read_text(encoding="utf-8")
    for key, value in {"base": build["base_url"], "version": version, "bentopdf_version": release["version"],
                       "bentopdf": release["repository"], "repository": REPOSITORY, "archive": name,
                       "archive_size": f"{(folder / name).stat().st_size / 1e6:.0f} MB", "parts": table,
                       "licenses": "\n".join(f'<li><a href="{licenses_at}{path.name}">{path.stem}</a></li>'
                                             for path in sorted(licenses.iterdir()))}.items():
        page = page.replace("{{" + key + "}}", value)
    (folder / "index.html").write_text(page, encoding="utf-8")
    shutil.copy(ROOT / "files/source.css", folder / "source.css")


def git_files(repository):
    """The files git knows about, and new ones it doesn't ignore."""
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=repository,
                            check=True, capture_output=True).stdout.decode()
    return sorted(file for file in listed.split("\0") if file and (repository / file).is_file())


def compress(site):
    """A .gz beside each large file, for nginx's gzip_static."""
    say("Compressing large files")

    def one(path):
        data = path.read_bytes()
        packed = gzip.compress(data, 9, mtime=0)
        if len(packed) < len(data) * 0.9:
            path.with_name(path.name + ".gz").write_bytes(packed)

    files = [path for path in site.rglob("*") if path.is_file() and path.suffix in COMPRESS
             and path.stat().st_size >= 1024]
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        list(pool.map(one, files))


def plain(member):
    """The same for everyone who builds it: no names or times from this computer."""
    member.uid = member.gid = 0
    member.uname = member.gname = "root"
    member.mtime = 0
    member.mode = 0o755 if member.isdir() or member.mode & 0o100 else 0o644
    return member


@contextmanager
def packed_tar(target):
    """A .tar.xz to add files to, packed by the xz program, which uses every processor."""
    tar_file = target.with_suffix("")
    with tarfile.open(tar_file, "w") as tar:
        yield tar
    run("xz", "--force", "-T0", "-6", tar_file)


def pack(folder, target):
    say(f"Packing {target.name}")
    with packed_tar(target) as tar:
        tar.add(folder, folder.name, recursive=False, filter=plain)
        for path in sorted(folder.rglob("*")):
            tar.add(path, f"{folder.name}/{path.relative_to(folder).as_posix()}", recursive=False, filter=plain)


def size(folder):
    """What it takes on a disk, counting a file in two places once."""
    seen = {}
    for path in folder.rglob("*"):
        if path.is_file():
            status = path.stat()
            seen[status.st_ino] = status.st_size
    return sum(seen.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build", help="which build: the name of a file in builds/")
    parser.add_argument("--work", type=Path, default=ROOT / "work", help="where to download and build")
    parser.add_argument("--no-install", action="store_true",
                        help="use the npm packages already in the work folder, when trying changes")
    parser.add_argument("--no-pack", action="store_true", help="leave out the .tar.xz")
    options = parser.parse_args()

    version = (ROOT / "VERSION").read_text().strip()
    release = read_json(ROOT / "bentopdf.json")
    extras = read_json(ROOT / "extras.json")
    build = read_json(ROOT / f"builds/{options.build}.json")
    source = options.work.resolve() / f"bentopdf-{release['version']}"
    source.parent.mkdir(parents=True, exist_ok=True)

    get_source(release, source)
    apply_patches(source)
    settings = {**os.environ, **build_settings(build, extras, version), "HUSKY": "0"}
    if not options.no_install:
        say("Installing BentoPDF's npm packages")
        # The versions in its lock file. No package needs its install script, so none run.
        run("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", cwd=source, env=settings)
    say("Building BentoPDF")
    run("npm", "run", "build", cwd=source, env=settings)

    folder = ROOT / "dist" / f"bentopdf-offline-{options.build}-{version}"
    shutil.rmtree(folder, ignore_errors=True)
    site = folder / build["base_url"].strip("/")
    licenses = site / "source/licenses"
    shutil.copytree(source / "dist", site)
    licenses.mkdir(parents=True)
    trim(site, build, languages_of(source))
    add_extras(extras, site, licenses, options.work / "downloads")
    add_source(source, site, licenses, build, release, extras, version)
    (site / "source/build.json").write_text(json.dumps(
        {"build": options.build, "version": version, "bentopdf": release["version"], "commit": release["commit"]},
        indent=2) + "\n")
    compress(site)
    shutil.copy(ROOT / "nginx/bentopdf.conf", folder / "nginx.conf")
    say(f"{folder.name}: {size(folder) / 1e6:.0f} MB")
    if not options.no_pack:
        packed = folder.with_name(folder.name + ".tar.xz")
        pack(folder, packed)
        digest = hashlib.sha256(packed.read_bytes()).hexdigest()
        (packed.parent / "SHA256SUMS").write_text(f"{digest}  {packed.name}\n")
        say(f"{packed.name}: {packed.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
