"""Tries the tools in a browser, the way people use them on a box: plain HTTP, at a name that isn't localhost, and with
no internet.

    python3 tests/browser.py dist/bentopdf-offline-box-0.1.0 [name of a test ...]

nginx serves the build with our nginx/bentopdf.conf. The browser can't find any other address, and a test fails if a page
asks for one, or for a file that isn't there. $CHROME is a browser to use instead of Playwright's (Chrome 138, the last
for Android 8 and 9, say).

Needs nginx, and the Python packages playwright, pypdf[crypto], and pillow.
"""
import argparse
import io
import json
import os
import re
import sys
import time
import traceback
import zipfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_files import picture_pdf, scan_pdf, table_pdf, text_pdf  # noqa: E402
from serve import Server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOST = "faya.spot"
PORT = int(os.environ.get("PORT", 8088))
SITE = f"http://{HOST}:{PORT}/bentopdf/"
TESTS = []


def test(function):
    TESTS.append(function)
    return function


class Browser:
    """A page, and what went wrong on it."""

    def __init__(self, browser, build):
        self.context = browser.new_context(accept_downloads=True, locale="en-US",
                                           viewport={"width": 1280, "height": 900})
        self.context.set_default_timeout(20_000)
        self.build = build
        self.problems = []
        self.context.on("request", self.asked)
        self.context.on("response", self.answered)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.problems.append(f"error on {self.page.url}: {error}"))
        self.page.on("console", self.logged)

    def asked(self, request):
        if not request.url.startswith((SITE, SITE.rstrip("/"), "data:", "blob:", "about:")):
            self.problems.append(f"{self.page.url} asked for {request.url}")

    def answered(self, response):
        if response.status >= 400:
            self.problems.append(f"{self.page.url} asked for {response.url}: {response.status}")

    def logged(self, message):
        if "Content Security Policy" in message.text or "Content-Security-Policy" in message.text:
            self.problems.append(f"{self.page.url}: {message.text}")

    def open(self, path=""):
        self.page.goto(SITE + path, wait_until="load")
        return self.page

    def tool(self, name, *files):
        """Opens a tool and gives it files: (name, contents)."""
        page = self.open(name)
        page.locator("#file-input").set_input_files([
            {"name": file, "mimeType": "application/pdf", "buffer": data} for file, data in files])
        page.wait_for_timeout(500)
        page.locator("#loader-modal").wait_for(state="hidden")
        return page

    def status(self, address):
        """Whether an address on the box answers, and where it leads."""
        return self.page.evaluate("async address => { const a = await fetch(address); return [a.status, a.url] }",
                                  address)

    def download(self, press, timeout=120_000):
        """What a press downloads. BentoPDF says what went wrong in a box on the page, so pass that on."""
        deadline = time.time() + timeout / 1000
        got = []
        self.page.on("download", got.append)
        press()
        while not got:
            self.page.wait_for_timeout(100)
            alert = self.page.locator("#alert-modal:visible")
            if alert.count() and not got:
                self.page.wait_for_timeout(500)
                if not got:
                    raise AssertionError("the page says: " + " ".join(alert.inner_text().split()))
            if time.time() > deadline:
                raise AssertionError("nothing was downloaded")
        self.page.remove_listener("download", got.append)
        return Path(got[0].path()).read_bytes()

    def press_process(self):
        return self.download(self.page.locator("#process-btn").click)


def texts(data, password=None):
    reader = PdfReader(io.BytesIO(data), password=password)
    return [" ".join(page.extract_text().split()) for page in reader.pages]


def check(actual, expected):
    assert actual == expected, f"got {actual!r}, not {expected!r}"


ONE = ("one.pdf", text_pdf(["Alpha", "Bravo"]))
TWO = ("two.pdf", text_pdf(["Charlie"]))
THREE = ("three.pdf", text_pdf(["Alpha", "Bravo", "Charlie"]))


@test
def plain_http(browser):
    """The page is what browsers call insecure, as on a box, and has what plain HTTP leaves out."""
    page = browser.open()
    check(page.evaluate("isSecureContext"), False)
    unique = page.evaluate("crypto.randomUUID()")
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", unique), unique


@test
def home_page(browser):
    """Every tool on the home page opens, the ones turned off aren't there, and the footer leads to the source code."""
    build = json.loads((ROOT / "builds/box.json").read_text())
    page = browser.open()
    page.locator("a[href$='merge-pdf.html']").first.wait_for()
    links = sorted(set(page.eval_on_selector_all("#app a[href]", "links => links.map(link => link.href)")))
    names = {link.rsplit("/", 1)[1].removesuffix(".html") for link in links}
    assert len(names) > 95, f"only {len(names)} tools: {sorted(names)}"
    check(names & set(build["disabled_tools"]), set())
    for link in links:
        check(browser.status(link), [200, link])
    page.get_by_role("link", name="Source code and licenses").click()
    page.wait_for_url("**/source/index.html")
    page.get_by_role("heading", name="Source code and licenses").wait_for()
    for link in page.eval_on_selector_all("a[href^='/']", "links => links.map(link => link.href)"):
        check(browser.status(link), [200, link])


@test
def every_tool_opens(browser):
    """Each tool's page loads everything it asks for, with no errors."""
    for path in sorted((browser.build / "bentopdf").glob("*.html")):
        browser.open(path.stem)
        browser.page.wait_for_timeout(150)


@test
def every_language(browser):
    """Each language's home page and one tool, and an address on it that doesn't exist."""
    languages = [path.name for path in sorted((browser.build / "bentopdf/locales").iterdir()) if path.name != "en"]
    check(len(languages), 23)
    for language in languages:
        page = browser.open(language)
        check(page.locator("html").get_attribute("lang"), language)
        page.locator("a[href*='merge-pdf']").first.wait_for()
        page = browser.open(f"{language}/merge-pdf")
        page.locator("#file-input").wait_for(state="attached")
    check(browser.status(SITE + "en/merge-pdf"), [200, SITE + "merge-pdf"])
    check(browser.status(SITE + "no-such-page"), [404, SITE + "no-such-page"])
    browser.problems = [problem for problem in browser.problems if "no-such-page" not in problem]


@test
def merge(browser):
    browser.tool("merge-pdf", ONE, TWO)
    browser.page.get_by_text("two.pdf").first.wait_for()
    check(texts(browser.press_process()), ["Alpha", "Bravo", "Charlie"])


@test
def reorder(browser):
    page = browser.tool("organize-pdf", THREE)
    page.locator("#page-order-input").fill("3,1,2")
    page.locator("#apply-order-btn").click()
    page.locator("#alert-ok").click()
    check(texts(browser.press_process()), ["Charlie", "Alpha", "Bravo"])


@test
def split(browser):
    page = browser.tool("extract-pages", THREE)
    page.locator("#pages-to-extract").fill("2")
    data = browser.press_process()
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as files:
            data = files.read(files.namelist()[0])
    check(texts(data), ["Bravo"])


@test
def edit_text(browser):
    """Changes a line of text that's in the PDF."""
    page = browser.tool("edit-pdf-text", ONE)
    page.locator("#text-editor-app canvas#page").wait_for()
    page.locator("#overlay .para-box").wait_for()
    page.locator("#overlay .para-box").click()
    page.locator("#overlay .editor").wait_for()
    page.keyboard.press("Control+A")
    page.keyboard.type("Changed")
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    check(texts(browser.download(page.locator("#save").click))[0], "Changed")


@test
def pdf_editor(browser):
    """The editor for notes, highlights, and shapes opens a PDF and gives it back."""
    page = browser.tool("edit-pdf", ONE)
    save = page.locator("#download-edited-pdf")
    save.wait_for()
    page.wait_for_timeout(2000)
    check(texts(browser.download(save.click)), ["Alpha", "Bravo"])


@test
def sign(browser):
    """Draws a signature and puts it on the page."""
    browser.page.set_viewport_size({"width": 1280, "height": 1600})  # The whole viewer, with its dialog.
    page = browser.tool("sign-pdf", ONE)
    viewer = page.frame_locator("#canvas-container-sign iframe")
    viewer.locator(".page[data-page-number='1'] .textLayer").wait_for()
    viewer.locator("#editorSignatureButton").click()
    viewer.locator("#editorSignatureAddSignature").click()
    viewer.locator("#addSignatureDrawButton").click()
    box = viewer.locator("#addSignatureDraw").bounding_box()
    page.mouse.move(box["x"] + 40, box["y"] + 40)
    page.mouse.down()
    for step in range(1, 12):
        page.mouse.move(box["x"] + 40 + 20 * step, box["y"] + 40 + 50 * (step % 2))
    page.mouse.up()
    viewer.locator("#addSignatureAddButton").click()
    viewer.locator(".signatureEditor").wait_for()
    page.wait_for_timeout(500)
    page.locator("#flatten-signature-toggle").set_checked(True, force=True)
    signed = browser.press_process()
    check(texts(signed), ["Alpha", "Bravo"])
    before, after = (len(PdfReader(io.BytesIO(data)).pages[0].get_contents().get_data()) for data in (ONE[1], signed))
    drawings = PdfReader(io.BytesIO(signed)).pages[0]["/Resources"].get("/XObject", {})
    assert after > before and len(drawings) > 0, "no signature on the page"


@test
def fill_form(browser):
    page = browser.tool("form-filler", ("form.pdf", text_pdf(["Name:"], form=True)))
    viewer = page.frame_locator("#pdf-viewer-container iframe")
    field = viewer.locator(".annotationLayer input").first
    field.fill("Aminata")
    field.press("Tab")
    filled = browser.press_process()
    check(PdfReader(io.BytesIO(filled)).get_fields()["name"]["/V"], "Aminata")


@test
def compress(browser):
    picture = picture_pdf()
    page = browser.tool("compress-pdf", ("picture.pdf", picture))
    page.locator("#process-btn").wait_for()
    smaller = browser.press_process()
    check(len(PdfReader(io.BytesIO(smaller)).pages), 1)
    assert len(smaller) < len(picture) * 0.8, f"{len(picture)} bytes became {len(smaller)}"


@test
def protect(browser):
    page = browser.tool("protect-pdf", ONE)
    page.locator("#user-password-input").fill("mango")
    locked = browser.press_process()
    assert PdfReader(io.BytesIO(locked)).is_encrypted
    check(texts(locked, "mango"), ["Alpha", "Bravo"])


@test
def ocr(browser):
    """Reads a scan in English, and copies the words, which plain HTTP makes harder."""
    font = browser.build / "bentopdf/fonts/ocr/NotoSans-Regular.ttf"
    page = browser.tool("ocr-pdf", ("scan.pdf", scan_pdf("The market opens\nat seven on Monday.", font)))
    page.locator("#lang-list input[value='eng']").check()
    check(page.locator("#lang-list input").count(), 24)
    page.locator("#process-btn").click()
    page.locator("#ocr-results").wait_for(timeout=180_000)
    found = page.locator("#ocr-text-output").input_value()
    check(" ".join(found.split()), "The market opens at seven on Monday.")
    page.evaluate("document.addEventListener('copy', () => { window.copied = String(document.activeElement.value) })")
    page.locator("#copy-text-btn").click()
    check(page.evaluate("window.copied"), found)
    check(texts(browser.download(page.locator("#download-searchable-pdf").click)),
          ["The market opens at seven on Monday."])


@test
def ocr_arabic(browser):
    """Another language's data and font come from the box too."""
    font = browser.build / "bentopdf/fonts/ocr/NotoNaskhArabic-Regular.ttf"
    page = browser.tool("ocr-pdf", ("scan.pdf", scan_pdf("السوق مفتوح", font)))
    page.locator("#lang-list input[value='ara']").check()
    page.locator("#process-btn").click()
    page.locator("#ocr-results").wait_for(timeout=180_000)
    found = page.locator("#ocr-text-output").input_value()
    assert re.search("[\u0600-\u06ff]", found), found


def pictures_to_pdf(browser, tool, files, quality="medium"):
    """The pages' sizes, and whether the tool loaded PyMuPDF."""
    page = browser.open(tool)
    page.locator("#file-input").set_input_files([
        {"name": name, "mimeType": f"image/{name.rsplit('.', 1)[1]}", "buffer": data} for name, data in files])
    page.locator("#jpg-pdf-quality").select_option(quality)
    pages = PdfReader(io.BytesIO(browser.press_process())).pages
    loaded = page.evaluate("performance.getEntriesByType('resource').some(file => file.name.includes('pyodide'))")
    return [(round(page.mediabox.width), round(page.mediabox.height)) for page in pages], loaded


@test
def pictures(browser):
    """JPG and PNG pictures become a PDF without PyMuPDF, which is too large for phones with 1 GB of memory. Photos
    taken with the phone on its side are turned upright, and scans keep their size."""
    def picture(kind, **settings):
        file = io.BytesIO()
        Image.linear_gradient("L").resize((400, 200)).convert("RGB").save(file, kind, **settings)
        return file.getvalue()
    turned = Image.Exif()
    turned[0x0112] = 6
    files = [("plain.jpg", picture("JPEG")), ("turned.jpg", picture("JPEG", exif=turned)),
             ("scan.jpg", picture("JPEG", dpi=(200, 200)))]
    upright, sideways = (300, 150), (150, 300)
    check(pictures_to_pdf(browser, "jpg-to-pdf", files, "high"), ([upright, sideways, (144, 72)], False))
    check(pictures_to_pdf(browser, "jpg-to-pdf", files), ([upright, sideways, upright], False))
    files.append(("plain.png", picture("PNG")))
    for quality, scan in (("high", (144, 72)), ("low", upright)):
        check(pictures_to_pdf(browser, "image-to-pdf", files, quality), ([upright, sideways, scan, upright], False))
    # The browser can't read this type, so it still takes PyMuPDF.
    check(pictures_to_pdf(browser, "image-to-pdf", [("plain.tiff", picture("TIFF"))]), ([upright], True))


@test
def memory_note(browser):
    """Tools that always load PyMuPDF say on a phone that they need 2 GB of memory. Computers don't show it."""
    check(browser.tool("pdf-to-word", ONE).locator("#memory-note").is_visible(), False)
    phone = browser.context.browser.new_context(viewport={"width": 320, "height": 568}, has_touch=True, is_mobile=True)
    page = phone.new_page()
    for address, words in (("pdf-to-word", "2 GB of memory"), ("fr/pdf-to-word", "2 Go de mémoire")):
        page.goto(SITE + address)
        page.locator("#memory-note").wait_for()
        assert words in page.locator("#memory-note").inner_text(), page.locator("#memory-note").inner_text()
    page.goto(SITE + "jpg-to-pdf")
    page.wait_for_timeout(1000)
    check(page.locator("#memory-note").count(), 0)
    phone.close()


@test
def pdf_to_word(browser):
    """Uses PyMuPDF."""
    browser.tool("pdf-to-word", ONE)
    browser.page.locator("#process-btn").wait_for()
    with zipfile.ZipFile(io.BytesIO(browser.press_process())) as document:
        words = document.read("word/document.xml").decode()
    assert "Alpha" in words and "Bravo" in words


@test
def pdf_to_excel(browser):
    browser.tool("pdf-to-excel", ("prices.pdf", table_pdf([["Item", "Price"], ["Rice", "25"], ["Salt", "4"]])))
    browser.page.locator("#process-btn").wait_for()
    with zipfile.ZipFile(io.BytesIO(browser.press_process())) as book:
        cells = "".join(book.read(name).decode() for name in book.namelist() if name.endswith(".xml"))
    assert "Rice" in cells and "Price" in cells


@test
def pdf_to_pdfa(browser):
    """Uses Ghostscript."""
    browser.tool("pdf-to-pdfa", ONE)
    browser.page.locator("#process-btn").wait_for()
    data = browser.press_process()
    assert b"pdfaid" in data or b"OutputIntent" in data
    check(texts(data), ["Alpha", "Bravo"])


@test
def pdf_to_json(browser):
    """Uses CoherentPDF."""
    page = browser.open("pdf-to-json")
    page.locator("#pdfFiles").set_input_files({"name": ONE[0], "mimeType": "application/pdf", "buffer": ONE[1]})
    data = browser.download(page.locator("#convertBtn").click)
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as files:
            data = files.read(files.namelist()[0])
    assert isinstance(json.loads(data), list)


@test
def pdf_to_jpg(browser):
    browser.tool("pdf-to-jpg", TWO)
    browser.page.locator("#process-btn").wait_for()
    data = browser.press_process()
    assert data[:2] in (b"\xff\xd8", b"PK"), data[:4]


@test
def workflow(browser):
    """The steps that need random IDs, which plain HTTP leaves out."""
    page = browser.open("pdf-workflow")
    kinds = ["PDFInputNode", "RepairNode", "LinearizeNode", "EncryptNode", "DownloadPDFNode"]
    nodes = [{"id": str(i), "type": kind, "position": {"x": 300 * i, "y": 0},
              "controls": {}} for i, kind in enumerate(kinds)]
    joins = [{"id": f"c{i}", "source": str(i), "sourceOutput": "pdf", "target": str(i + 1), "targetInput": "pdf"}
             for i in range(len(kinds) - 1)]
    page.locator("#rete-container").wait_for()
    page.wait_for_timeout(1000)
    with page.expect_file_chooser() as chooser:
        page.locator("#import-btn").click()
    chooser.value.set_files({"name": "workflow.json", "mimeType": "application/json", "buffer": json.dumps(
        {"version": 1, "nodes": nodes, "connections": joins}).encode()})
    page.get_by_text("Upload one or more PDF files").last.click()
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Upload PDFs").click()
    chooser.value.set_files({"name": "one.pdf", "mimeType": "application/pdf", "buffer": ONE[1]})
    page.get_by_text("one.pdf").first.wait_for()
    page.get_by_text("Protect PDF", exact=True).last.click()
    page.locator("#settings-content input").first.fill("mango")
    page.locator("#settings-content input").first.press("Tab")
    locked = browser.download(page.locator("#run-btn").click)
    check(texts(locked, "mango"), ["Alpha", "Bravo"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build", type=Path)
    parser.add_argument("tests", nargs="*")
    options = parser.parse_args()
    screenshots = ROOT / "screenshots"
    screenshots.mkdir(exist_ok=True)
    failed = []
    with Server(options.build, PORT), sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("CHROME") or None, args=[
            "--no-proxy-server", f"--host-resolver-rules=MAP {HOST} 127.0.0.1, MAP * ~NOTFOUND",
            *(["--no-sandbox"] if os.geteuid() == 0 else [])])
        print(f"Chromium {browser.version}")
        for function in TESTS:
            if options.tests and function.__name__ not in options.tests:
                continue
            started = time.time()
            tab = Browser(browser, options.build.resolve())
            try:
                function(tab)
                assert not tab.problems, "\n".join(tab.problems[:10])
                print(f"ok      {function.__name__} ({time.time() - started:.1f} s)", flush=True)
            except Exception:  # Go on to the next test, and list them all at the end.
                failed.append(function.__name__)
                print(f"FAILED  {function.__name__}\n{traceback.format_exc(limit=-1)}", flush=True)
                for problem in tab.problems[:10]:
                    print(f"        {problem}")
                tab.page.screenshot(path=screenshots / f"{function.__name__}.png")
            tab.context.close()
        browser.close()
    if failed:
        print(f"::error::Browser tests failed: {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
