"""Checks a finished build's files, without a browser.

    python3 tests/check_build.py dist/bentopdf-offline-box-0.1.0

- Every address in its code is one we know about, and none is loaded (KNOWN says why for each). A new one after moving
  to a newer BentoPDF needs a look: it may be something the build should bring along.
- Every tool on the home page has its page, in every language, and the tools that are turned off have none.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SIGNING = "signing with a certificate and adding timestamps, which are turned off"
# Hosts named in the code, and why the build never asks them for anything.
KNOWN = {
    "cdn.jsdelivr.net": "defaults that our settings replace: PyMuPDF, Ghostscript, CoherentPDF, Tesseract, and editor fonts",
    "rawcdn.githack.com": "defaults that our settings replace: fonts",
    "fonts.googleapis.com": "a style rule in the PDF editor that browsers skip, since it isn't at the start",
    "bentopdf-cors-proxy.bentopdf.workers.dev": SIGNING,
    "freetsa.org": SIGNING,
    "timestamp.apple.com": SIGNING,
    "timestamp.digicert.com": SIGNING,
    "timestamp.entrust.net": SIGNING,
    "timestamp.sectigo.com": SIGNING,
    "ts.ssl.com": SIGNING,
    "tsa.mesign.com": SIGNING,
    "cdnjs.cloudflare.com": "a way of opening PDFs in jsPDF that BentoPDF doesn't use",
}
# Names in standards and formats, links in comments and messages, and examples.
NAMES = re.compile(
    r"(^|\.)(w3\.org|xfa\.org|adobe\.com|openxmlformats\.org|microsoft\.com|purl\.org|idpf\.org|color\.org|"
    r"apache\.org|eclipse\.org|mozilla\.org|mozilla\.github\.io|namespaceuri|example\.com|example\.org|foo\.bar|"
    r"localhost|github\.com|github\.io|chevrotain\.io|langium\.org|rolldown\.rs|reactjs\.org|konvajs\.org|"
    r"tailwindcss\.com|i18next\.com|locize\.com|opencollective\.com|emscripten\.org|wikipedia\.org|coherentpdf\.com|"
    r"bentopdf\.com|langedge\.jp|pdf-lib\.js\.org|npmjs\.com|pyodide\.org|python\.org|sheetjs\.com|"
    r"oasis-open\.org|openoffice\.org|purl\.oclc\.org|sodipodi\.sourceforge\.net|inkscape\.org|gnu\.org|unicode\.org|readthedocs\.io|"
    r"stackoverflow\.com|developer\.mozilla\.org|bugzilla\.mozilla\.org|ietf\.org|npms\.io)$")


def main():
    folder = Path(sys.argv[1])
    build = json.loads((ROOT / f"builds/{json.loads(next(folder.glob('*/source/build.json')).read_text())['build']}.json")
                       .read_text())
    site = folder / build["base_url"].strip("/")
    problems = []

    unknown = {}
    for path in site.rglob("*"):
        if path.suffix in {".js", ".mjs", ".css"}:
            text = path.read_text(encoding="utf-8", errors="replace")
            for host in set(re.findall(r"(?:https?|wss?):\\?/\\?/([\w-]+(?:\.[\w-]+)+)", text)):
                if host not in KNOWN and not NAMES.search(host):
                    unknown.setdefault(host, []).append(path.relative_to(site).as_posix())
        elif path.suffix == ".html":
            text = path.read_text(encoding="utf-8")
            for tag in re.findall(r"<(?:script|img|iframe|source|link)\b[^>]*>", text):
                if re.search(r"""(?:src|href)=["'](?:https?:)?//""", tag) and not re.search(
                        r"""rel=["'](?:canonical|alternate|author|me)["']""", tag):
                    problems.append(f"{path.relative_to(site)} loads something from the internet: {tag}")
    problems += [f"New address in the code: {host}, in {', '.join(sorted(files)[:3])}"
                 for host, files in sorted(unknown.items())]

    languages = sorted(path.name for path in (site / "locales").iterdir())
    print(f"{len(languages)} languages: {' '.join(languages)}")
    if len(languages) != 24:
        problems.append(f"{len(languages)} languages, not 24")
    # The home page's list, from the same file BentoPDF makes it from.
    code = "".join(path.read_text(encoding="utf-8") for path in (site / "assets").glob("*.js"))
    tools = set(re.findall(r"[`\"']" + re.escape(build["base_url"]) + r"([a-z0-9-]+)\.html[`\"']", code))
    tools -= {"wasm-settings"}
    if len(tools) < 100:
        problems.append(f"Only {len(tools)} tools found in the code")
    for language in languages:
        pages = site if language == "en" else site / language
        for tool in sorted(tools):
            there = (pages / f"{tool}.html").exists()
            if there == (tool in build["disabled_tools"]):
                problems.append(f"{language}/{tool}: " + ("still there" if there else "missing"))
    print(f"{len(tools)} tools, {len(tools & set(build['disabled_tools']))} of them turned off")

    if (site / "libreoffice-wasm").exists() == ("libreoffice-wasm" in build["remove"]):
        problems.append("libreoffice-wasm isn't as builds/ says")

    def total(files):
        return sum(status.st_size for status in {file.stat().st_ino: file.stat() for file in files}.values()) / 1e6

    files = [path for path in site.rglob("*") if path.is_file()]
    print(f"{total(files):.0f} MB in {len(files)} files, of which:")
    for name in sorted(site.iterdir()):
        if name.is_dir() and name.name not in languages:
            print(f"  {name.name}: {total(path for path in name.rglob('*') if path.is_file()):.0f} MB")
    print(f"  pages: {total(path for path in files if path.suffix == '.html'):.0f} MB")
    print(f"  compressed copies (.gz), counted above too: "
          f"{total(path for path in files if path.suffix == '.gz' and 'traineddata' not in path.name):.0f} MB")

    for problem in problems[:40]:
        print(f"PROBLEM: {problem}")
    if len(problems) > 40:
        print(f"... and {len(problems) - 40} more")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
