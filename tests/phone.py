"""Tries the main tools on an emulated phone with 1 GB of memory, with small and large PDFs, and says where they fail.

    python3 tests/phone.py dist/bentopdf-offline-box-0.1.0 --size small --results results/small.json
    python3 tests/phone.py --sum-up results/*.json

The phone is an Android emulator that's already running, with Chromium installed (.github/workflows/phone.yml starts one
like a Tecno Pop 3). nginx serves the build on plain HTTP, and the phone opens it as http://faya.spot, as on a box. The
browser starts again for each tool, and its other tabs are closed.

--computer /path/to/chrome tries the same in Chrome on a computer, in a window the size of a phone's. It has no memory
limit, so it's for checking the test itself: every tool should work there.

Needs nginx and adb, and the Python packages websocket-client, pypdf[crypto], and pillow. It doesn't replace a real
phone: the emulator uses the computer's processor, which is many times faster.
"""
import argparse
import base64
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

import websocket
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phone_files  # noqa: E402
from serve import Server  # noqa: E402

PORT = 8088
DEBUG_PORT = 9333
SITE = f"http://faya.spot:{PORT}/bentopdf/"
FLAGS = ["--disable-fre", "--no-first-run", "--no-default-browser-check", "--disable-notifications"]
SIZES = ["small", "medium", "large", "scan-1", "scan-5"]  # phone_files.py says what's in each.
TOOLS = {}


class Failed(Exception):
    """What happened, in a few words: the first says which kind."""


class Paused(Exception):
    """On phones with 1 GB of memory or less, Chrome stops a page that uses more than 14% of the memory, and asks “Show
    original content?”. Show loads the page again, from the start, and Chrome then leaves the site alone."""


class Phone:
    """Chromium on the emulator, over adb."""
    package = "org.chromium.chrome"
    inbox = "/sdcard/bentopdf-test"
    downloads = "/sdcard/Download"
    server = "10.0.2.2"  # The computer that runs the emulator.

    def shell(self, command, check=True):
        return subprocess.run(["adb", "shell", command], check=check, capture_output=True, text=True,
                              timeout=120).stdout

    def prepare(self, files):
        flags = " ".join(["_", *FLAGS, f"'--host-resolver-rules=MAP faya.spot {self.server}, MAP * ~NOTFOUND'"])
        self.shell(f"echo {shlex.quote(flags)} > /data/local/tmp/chrome-command-line; "
                   f"chmod 644 /data/local/tmp/chrome-command-line; am set-debug-app --persistent {self.package}")
        for permission in ("READ_EXTERNAL_STORAGE", "WRITE_EXTERNAL_STORAGE"):
            self.shell(f"pm grant {self.package} android.permission.{permission}")
        self.shell(f"mkdir -p {self.inbox} {self.downloads}")
        for file in files:
            subprocess.run(["adb", "push", str(file), f"{self.inbox}/{file.name}"], check=True, capture_output=True)
        subprocess.run(["adb", "forward", f"tcp:{DEBUG_PORT}", "localabstract:chrome_devtools_remote"], check=True)
        return [f"{self.inbox}/{file.name}" for file in files]

    def start(self):
        self.shell(f"am force-stop {self.package}; rm -rf {self.downloads}; mkdir {self.downloads}; "
                   f"cd /data/data/{self.package} && rm -rf app_tabs app_chrome/Default/Preferences; "
                   "sleep 1; logcat -c; dmesg -c > /dev/null", check=False)
        self.shell(f"am start -W -n {self.package}/com.google.android.apps.chrome.Main -d about:blank")
        self.watch = subprocess.Popen(["adb", "shell", WATCH], stdout=subprocess.PIPE, text=True)
        self.memory = []
        threading.Thread(target=lambda out: self.memory.extend(out), args=[self.watch.stdout], daemon=True).start()

    def stop(self):
        self.watch.kill()
        self.watch.wait()
        self.shell(f"am force-stop {self.package}", check=False)

    def got(self):
        """The name of the finished download. On plain HTTP, Chrome first says “File can’t be downloaded securely” and
        waits, so this presses Keep, as people have to."""
        names = self.shell(f"ls -A {self.downloads}", check=False).splitlines()
        finished = [name for name in names if not name.startswith(".") and not name.endswith(".crdownload")]
        if finished and len(names) == 1:
            return finished[0]
        if names and not finished and not self.tap("Keep") and "Download file again?" in self.screen():
            self.tap("Download")
        return None

    def tap(self, words):
        """Presses a button of the browser's own, outside the page. False if it isn't on the screen."""
        button = re.search(rf'text="{words}"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', self.screen())
        if button:
            left, top, right, bottom = map(int, button.groups())
            self.shell(f"input tap {(left + right) // 2} {(top + bottom) // 2}")
        return bool(button)

    def show_again(self):
        """Answers “Show original content?”. False if Chrome isn't asking."""
        for _ in range(5):
            if self.tap("Show"):
                return True
            time.sleep(1)
        return False

    def read(self, name):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["adb", "pull", f"{self.downloads}/{name}", f"{folder}/file"], check=True,
                           capture_output=True)
            return Path(folder, "file").read_bytes()

    def killed(self):
        """What Android says about stopping the browser's processes."""
        log = self.shell("dmesg -c; logcat -d -v brief", check=False).splitlines()
        wanted = re.compile(r"lowmemorykiller: Kill.* adj 0,|am_kill|Process org\.chromium.* has died|Killing .*org\.chromium"
                            r"|FATAL EXCEPTION|Fatal signal|OutOfMemory|Out of memory|oom-killer")
        ordinary = re.compile("isolated not needed|stop org.chromium")
        return [line for line in log if wanted.search(line) and not ordinary.search(line)][-15:]

    def on_screen(self):
        """The words on the screen, such as a question from the browser that waits for an answer."""
        return ["on the screen: " + " | ".join(re.findall(r'(?:text|content-desc)="([^"]+)"', self.screen()))[:600]]

    def screen(self):
        self.shell("rm -f /data/local/tmp/screen.xml; uiautomator dump /data/local/tmp/screen.xml", check=False)
        return self.shell("cat /data/local/tmp/screen.xml", check=False)

    def most_memory(self):
        """The most memory that the browser had for itself, in MB, the most that one page had, and the least that the
        phone had left."""
        used, left, now, page = 0, None, 0, 0
        for line in self.memory:
            parts = line.split()
            if parts[:1] == ["free"] and len(parts) == 2:
                used, now = max(used, now), 0
                left = min(left or 1 << 40, int(parts[1]))
            elif parts[:1] == ["process"] and len(parts) == 6:
                # Pages it doesn't share with files or other processes, and those swapped out (in KB).
                own = (int(parts[3]) - int(parts[4])) * 4 + int(parts[5])
                now += own
                page = max(page, own) if "sandboxed" in parts[2] else page
        return {"browser_mb": round(max(used, now) / 1024), "page_mb": round(page / 1024),
                "left_mb": round((left or 0) / 1024)}

    def describe(self):
        def prop(name):
            return self.shell(f"getprop {name}").strip()
        memory = self.shell("cat /proc/meminfo")
        kilobytes = {name: int(value) for name, value in re.findall(r"(\w+): +(\d+) kB", memory)}
        browser = re.search(r"versionName=(\S+)", self.shell(f"dumpsys package {self.package}"))
        return {"android": prop("ro.build.version.release"), "api": prop("ro.build.version.sdk"),
                "processor": prop("ro.product.cpu.abi"), "low_ram": prop("ro.config.low_ram") or "not set",
                "memory_mb": kilobytes["MemTotal"] // 1024, "swap_mb": kilobytes["SwapTotal"] // 1024,
                "free_at_start_mb": kilobytes["MemAvailable"] // 1024,
                "screen": self.shell("wm size").split()[-1], "browser": browser and browser[1]}

    def picture(self, target):
        with open(target, "wb") as file:
            subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=file, timeout=60)


# Runs on the phone: twice a second, the memory that's left, and each browser process's name, memory, and swap.
WATCH = """
while :; do
  for p in $(ps -A -o PID,NAME | grep org.chromium.chrome | while read id name; do echo $id/$name; done); do
    name=${p#*/} p=${p%%/*}
    read size resident shared rest < /proc/$p/statm || continue
    swap=0; while read key value unit; do [ "$key" = VmSwap: ] && swap=$value; done < /proc/$p/status
    echo process $p $name $resident $shared $swap
  done 2>/dev/null
  while read key value unit; do [ "$key" = MemAvailable: ] && { echo free $value || exit; }; done < /proc/meminfo
  sleep 0.5
done
"""


# For the expressions that Page.run gives the page.
HELPERS = """
const frame = () => document.querySelector('iframe')?.contentDocument;
const $ = selector => document.querySelector(selector) ?? frame()?.querySelector(selector);
const seen = selector => ($(selector)?.getBoundingClientRect().width ?? 0) > 0;
"""


class Computer:
    """Chrome on this computer, with a phone's screen."""

    def __init__(self, chrome):
        self.chrome = chrome
        self.folder = Path(tempfile.mkdtemp())
        self.downloads = self.folder / "downloads"

    def prepare(self, files):
        return [str(file) for file in files]

    def start(self):
        shutil.rmtree(self.downloads, ignore_errors=True)
        self.downloads.mkdir()
        self.process = subprocess.Popen([
            self.chrome, "--headless=new", f"--remote-debugging-port={DEBUG_PORT}",
            f"--user-data-dir={self.folder}/data",
            "--host-resolver-rules=MAP faya.spot 127.0.0.1, MAP * ~NOTFOUND", "--no-proxy-server", *FLAGS,
            *(["--no-sandbox"] if os.geteuid() == 0 else []), "about:blank"], stderr=subprocess.DEVNULL)

    def stop(self):
        self.process.terminate()
        self.process.wait()

    def got(self):
        names = [path.name for path in self.downloads.iterdir()]
        return names[0] if names and not any(name.endswith(".crdownload") for name in names) else None

    def read(self, name):
        return (self.downloads / name).read_bytes()

    def show_again(self):
        return False

    def killed(self):
        return []

    def on_screen(self):
        return []

    def most_memory(self):
        return {}

    def describe(self):
        return {"browser": subprocess.run([self.chrome, "--version"], capture_output=True, text=True).stdout.strip()}


class Page:
    """The browser's tab, over the DevTools protocol."""

    def __init__(self, device, slow):
        self.device, self.number, self.answers = device, 0, {}
        for _ in range(60):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/list", timeout=5))
                address = next(tab["webSocketDebuggerUrl"] for tab in tabs if tab["type"] == "page")
                break
            except (OSError, StopIteration, ValueError):
                time.sleep(0.5)
        else:
            raise Failed("test problem: the browser didn't start")
        self.socket = websocket.create_connection(address, suppress_origin=True, timeout=1, max_size=None)
        self.say("Page.enable")
        self.say("Inspector.enable")
        if isinstance(device, Computer):
            self.say("Page.setDownloadBehavior", behavior="allow", downloadPath=str(device.downloads))
            self.say("Emulation.setDeviceMetricsOverride", width=320, height=568, deviceScaleFactor=1.5, mobile=True)
            self.say("Emulation.setTouchEmulationEnabled", enabled=True)
        if slow > 1:
            self.say("Emulation.setCPUThrottlingRate", rate=slow)

    def listen(self):
        """Takes in one message, if there's one within a second."""
        try:
            message = json.loads(self.socket.recv())
        except websocket.WebSocketTimeoutException:
            return
        except (websocket.WebSocketException, OSError) as error:
            raise Failed("closed: the whole browser stopped") from error
        if message.get("method") == "Inspector.targetCrashed":
            raise Failed("crashed: the page stopped (“Aw, Snap!”)")
        if message.get("method") == "Page.javascriptDialogOpening":
            self.number += 1
            self.socket.send(json.dumps({"id": self.number, "method": "Page.handleJavaScriptDialog",
                                         "params": {"accept": True}}))
        if "id" in message:
            self.answers[message["id"]] = message

    def say(self, method, **parameters):
        self.number += 1
        number = self.number
        try:
            self.socket.send(json.dumps({"id": number, "method": method, "params": parameters}))
        except (websocket.WebSocketException, OSError) as error:
            raise Failed("closed: the whole browser stopped") from error
        while number not in self.answers:
            self.in_time()
            self.listen()
        answer = self.answers.pop(number)
        if "Cannot find default execution context" in str(answer.get("error")):
            raise Paused
        if "error" in answer:
            raise Failed(f"test problem: {method}: {answer['error']['message']}")
        return answer["result"]

    def in_time(self):
        if time.time() > self.deadline:
            raise Failed(f"timed out: after {self.limit} seconds, still waiting for {self.waiting}")

    def allow(self, seconds):
        self.limit, self.deadline = seconds, time.time() + seconds

    limit, deadline, waiting = 0, float("inf"), "the browser"

    def run(self, script):
        """What a JavaScript expression gives. $ finds an element by its selector, also in the page's viewer."""
        found = self.say("Runtime.evaluate", returnByValue=True, awaitPromise=True, userGesture=True,
                         expression="(() => { %s return (%s) })()" % (HELPERS, script))
        if "exceptionDetails" in found:
            raise Failed("test problem: " + found["exceptionDetails"]["exception"]["description"].split("\n")[0])
        return found["result"].get("value")

    def wait(self, script):
        self.waiting = script
        while not self.run(script):
            self.complain()
            time.sleep(0.25)

    def complain(self):
        """BentoPDF says what went wrong in a box on the page."""
        self.in_time()
        title, text = self.run("seen('#alert-modal') ? [$('#alert-title').textContent, $('#alert-message').textContent]"
                               " : ['', '']")
        if text.strip() and not re.search("Success|Complete", title):
            raise Failed(f"error: the page says “{title.strip()}: {text.strip()}”")

    def press(self, selector):
        self.wait(f"seen({selector!r}) && !seen('#loader-modal')")
        self.run(f"void $({selector!r}).click()")

    def fill(self, selector, text):
        self.run(f"""(() => {{ const field = $({selector!r}); field.value = {json.dumps(text)};
            field.dispatchEvent(new Event('input', {{bubbles: true}}));
            field.dispatchEvent(new Event('change', {{bubbles: true}})) }})()""")

    def place(self, selector):
        """Scrolls to an element, and says where it is on the screen: its left, top, width, and height."""
        self.run(f"void $({selector!r}).scrollIntoView({{block: 'center'}})")
        found = f"""(() => {{ const element = $({selector!r}), box = element.getBoundingClientRect();
            const outer = element.ownerDocument === document ? {{left: 0, top: 0}} :
                document.querySelector('iframe').getBoundingClientRect();
            return [box.left + outer.left, box.top + outer.top, box.width, box.height] }})()"""
        time.sleep(0.5)
        left, top, width, height = self.run(found)
        self.run(f"scrollBy(0, {top + height / 2} - innerHeight / 2)")  # A dialog in the viewer needs this too.
        time.sleep(0.5)
        return self.run(found)

    def drag(self, *points):
        """Touches the screen, and moves the finger from point to point."""
        for i, (x, y) in enumerate(points):
            self.say("Input.dispatchTouchEvent", type="touchMove" if i else "touchStart",
                     touchPoints=[{"x": x, "y": y}])
            time.sleep(0.03)
        self.say("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def tap(self, selector, until):
        """Taps an element until an expression is true. The page can still be moving at the first try."""
        self.waiting = until
        while True:
            left, top, width, height = self.place(selector)
            self.drag((left + width / 2, top + height / 2))
            for _ in range(8):
                if self.run(until):
                    return
                time.sleep(0.5)
            self.complain()

    def open(self, tool, *files):
        """Opens a tool and gives it files that are on the phone."""
        self.say("Page.navigate", url=SITE + tool)
        self.wait("location.pathname.startsWith('/bentopdf/') && document.readyState === 'complete'")
        self.wait("!!$('#file-input')")
        time.sleep(1)
        field = self.say("Runtime.evaluate", expression="document.querySelector('#file-input')")["result"]["objectId"]
        self.say("DOM.setFileInputFiles", files=list(files), objectId=field)
        time.sleep(1)
        self.wait("!seen('#loader-modal')")

    def download(self, selector="#process-btn"):
        """What a button downloads."""
        self.press(selector)
        self.waiting = "the result"
        while not (name := self.device.got()):
            try:
                self.complain()
            except Paused:  # The file may be on its way already.
                time.sleep(3)
                self.device.got()
                time.sleep(3)
                if not (name := self.device.got()):
                    raise
                break
            time.sleep(0.5)
        return self.device.read(name)


def tool(name, sizes=("small", "medium", "large")):
    def add(function):
        TOOLS[name] = (function, sizes)
        return function
    return add


def reader(data, password=None):
    try:
        found = PdfReader(io.BytesIO(data), password=password)
        found.pages[0]
        return found
    except Exception as error:
        raise Failed(f"wrong result: not a PDF that opens ({error})") from error


def check(what, actual, expected):
    if actual != expected:
        raise Failed(f"wrong result: {what} {str(actual)[:80]}, not {str(expected)[:80]}")


def page_names(found):
    """The first line of each page: Page 1, Page 2..."""
    return [(page.extract_text().strip().split("\n") or [""])[0].strip() for page in found.pages]


def names(*numbers):
    return [f"Page {number}" for number in numbers]


@tool("Merge")
def merge(page, job):
    page.open("merge-pdf", job.file, job.other)
    page.wait("document.querySelectorAll('#file-list li').length === 2")
    check("pages", page_names(reader(page.download())), names(*range(1, job.pages + 1), 1))


@tool("Reorder pages")
def reorder(page, job):
    order = [job.pages, *range(1, job.pages)]
    page.open("organize-pdf", job.file)
    page.wait(f"document.querySelectorAll('#page-grid .page-thumbnail').length === {job.pages}")
    page.wait("!seen('#loader-modal')")
    page.fill("#page-order-input", ",".join(map(str, order)))
    page.press("#apply-order-btn")
    page.press("#alert-ok")
    check("pages", page_names(reader(page.download())), names(*order))


@tool("Split")
def split(page, job):
    page.open("extract-pages", job.file)
    page.wait("seen('#pages-to-extract')")
    page.fill("#pages-to-extract", "2")
    data = page.download()
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as files:
            data = files.read(files.namelist()[0])
    check("pages", page_names(reader(data)), names(2))


@tool("Rotate")
def rotate(page, job):
    page.open("rotate-pdf", job.file)
    page.press("#rotate-all-right")
    found = reader(page.download())
    check("turned", [each.rotation for each in found.pages], [90] * job.pages)


@tool("Fill in a form")
def form(page, job):
    page.open("form-filler", job.file)
    field = ".annotationLayer input"
    page.wait(f"seen({field!r})")
    page.tap(field, f"$({field!r}) === frame().activeElement")
    page.say("Input.insertText", text="Aminata")
    page.run(f"void $({field!r}).blur()")
    check("the field says", reader(page.download()).get_fields()["name"].get("/V"), "Aminata")


@tool("Sign with a drawing")
def sign(page, job):
    page.open("sign-pdf", job.file)
    page.wait("seen(\".page[data-page-number='1'] .textLayer\")")
    page.press("#editorSignatureButton")
    page.press("#editorSignatureAddSignature")
    page.press("#addSignatureDrawButton")
    page.wait("seen('#addSignatureDraw')")
    for _ in range(3):  # The dialog can still be moving at the first try.
        left, top, width, height = page.place("#addSignatureDraw")
        page.drag(*[(left + width * (0.15 + 0.06 * i), top + height * (0.3 + 0.4 * (i % 2))) for i in range(12)])
        time.sleep(1)
        if not page.run("$('#addSignatureAddButton').disabled"):
            break
    page.press("#addSignatureAddButton")
    page.wait("seen('.signatureEditor')")
    time.sleep(1)
    page.run("(() => { const box = $('#flatten-signature-toggle'); if (!box.checked) box.click() })()")
    found = reader(page.download())
    check("pages", len(found.pages), job.pages)
    before = PdfReader(job.original).pages[0]["/Resources"].get("/XObject", {})
    if len(found.pages[0]["/Resources"].get("/XObject", {})) <= len(before):
        raise Failed("wrong result: no signature on the page")


@tool("PDF editor")
def editor(page, job):
    page.open("edit-pdf", job.file)
    page.wait("seen('#download-edited-pdf')")
    time.sleep(5)
    check("pages", page_names(reader(page.download("#download-edited-pdf"))), names(*range(1, job.pages + 1)))


@tool("Edit text")
def edit_text(page, job):
    page.open("edit-pdf-text", job.file)
    page.wait("seen('#overlay .para-box')")
    page.tap("#overlay .para-box", "seen('#overlay .editor')")
    page.say("Input.dispatchKeyEvent", type="keyDown", key="a", code="KeyA", windowsVirtualKeyCode=65, modifiers=2,
             commands=["selectAll"])
    page.say("Input.insertText", text="Changed")
    for kind in ("keyDown", "keyUp"):
        page.say("Input.dispatchKeyEvent", type=kind, key="Escape", code="Escape", windowsVirtualKeyCode=27)
    time.sleep(1)
    found = reader(page.download("#save"))
    check("pages", len(found.pages), job.pages)
    if "Changed" not in found.pages[0].extract_text():
        raise Failed("wrong result: the text didn't change")


@tool("Compress")
def compress(page, job):
    page.open("compress-pdf", job.file)
    data = page.download()
    check("pages", len(reader(data).pages), job.pages)
    job.note = f"{Path(job.original).stat().st_size / 1e6:.1f} MB became {len(data) / 1e6:.1f} MB"


@tool("Protect with a password")
def protect(page, job):
    page.open("protect-pdf", job.file)
    page.wait("seen('#user-password-input')")
    page.fill("#user-password-input", "mango")
    data = page.download()
    check("locked", PdfReader(io.BytesIO(data)).is_encrypted, True)
    check("pages", page_names(reader(data, "mango")), names(*range(1, job.pages + 1)))


@tool("PDF to Word")
def word(page, job):
    page.open("pdf-to-word", job.file)
    data = page.download()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as document:
            text = document.read("word/document.xml").decode()
    except (zipfile.BadZipFile, KeyError) as error:
        raise Failed("wrong result: not a Word file that opens") from error
    if f"Page {job.pages}" not in " ".join(re.findall(r">([^<]+)<", text)):
        raise Failed("wrong result: the last page isn't there")


@tool("PDF to text")
def text(page, job):
    page.open("pdf-to-text", job.file)
    found = page.download().decode("utf-8", "replace")
    check("pages", re.findall(r"Page \d+", found), names(*range(1, job.pages + 1)))


@tool("Pictures to PDF")
def pictures(page, job):
    page.open("jpg-to-pdf", *job.pictures)
    check("pages", len(reader(page.download()).pages), len(job.pictures))


@tool("Images to PDF")
def images(page, job):
    page.open("image-to-pdf", *job.pictures)
    check("pages", len(reader(page.download()).pages), len(job.pictures))


@tool("PDF to PDF/A")
def pdfa(page, job):
    page.open("pdf-to-pdfa", job.file)
    check("pages", len(reader(page.download()).pages), job.pages)


@tool("Read a scan", sizes=("scan-1", "scan-5"))
def ocr(page, job):
    page.open("ocr-pdf", job.file)
    page.wait("!!$(\"#lang-list input[value='eng']\")")
    page.run("void $(\"#lang-list input[value='eng']\").click()")
    page.press("#process-btn")
    page.wait("seen('#ocr-results')")
    found = page.run("$('#ocr-text-output').value")
    lines = sum(f"Page {number} line {line}." in found for number in range(1, job.pages + 1) for line in range(1, 21))
    if lines < 16 * job.pages:
        raise Failed(f"wrong result: read {lines} of {20 * job.pages} lines")
    check("pages", len(reader(page.download("#download-searchable-pdf")).pages), job.pages)


class Job:
    """A size's files: where they are on the phone, and how many pages the PDF has."""
    note = ""


def try_tool(device, name, job, slow, limit, screenshots):
    function, job.note, page = TOOLS[name][0], "", None
    device.start()
    started, pauses = time.time(), 0
    try:
        page = Page(device, slow)
        while True:
            page.allow(limit)
            started = time.time()
            try:
                function(page, job)
                break
            except Paused:
                pauses += 1
                if not device.show_again() or pauses > 3:
                    raise Failed("paused: Chrome stopped the page to save memory, again and again") from None
                time.sleep(3)
        result = "worked"
    except Failed as error:
        result = str(error)
    except Exception as error:  # Go on to the next tool.
        result = f"test problem: {type(error).__name__}: {error}"
    seconds = round(time.time() - started, 1)
    entry = {"tool": name, "size": job.size, "slow": slow, "result": result, "seconds": seconds, "pauses": pauses,
             "note": job.note,
             **device.most_memory()}
    if result != "worked":
        entry["log"] = device.killed() + device.on_screen()
        try:
            if isinstance(device, Phone):
                device.picture(screenshots / f"{job.size}-{slow}-{function.__name__}.png")
            elif page:
                page.allow(10)
                (screenshots / f"{job.size}-{slow}-{function.__name__}.png").write_bytes(
                    base64.b64decode(page.say("Page.captureScreenshot")["data"]))
        except (Failed, subprocess.SubprocessError):
            pass
    device.stop()
    return entry


def sum_up(files):
    """A table of every result, as Markdown."""
    runs = [json.loads(Path(file).read_text(encoding="utf-8")) for file in files]
    lines = ["## BentoPDF on an emulated phone", ""]
    for run in runs:
        line = "- " + ", ".join(f"{name.replace('_', ' ')}: {value}" for name, value in run["device"].items()
                                if name != "free_at_start_mb")  # It differs a little each time.
        if line not in lines:
            lines.append(line)
    for memory, slow in sorted({(run["device"].get("memory_mb", 0), entry["slow"]) for run in runs
                                for entry in run["results"]}):
        title = f"With {round(memory / 1024)} GB of memory" if memory else "On a computer"
        entries = {(e["tool"], e["size"]): e for run in runs if run["device"].get("memory_mb", 0) == memory
                   for e in run["results"] if e["slow"] == slow}
        sizes = [size for size in SIZES if any(tried == size for _, tried in entries)]
        lines += ["", f"### {title}" + (f", and the page's main thread {slow} times slower" if slow > 1 else ""), "",
                  "| Tool | " + " | ".join(sizes) + " |", "|---" * (len(sizes) + 1) + "|"]
        for name in TOOLS:
            if any((name, size) in entries for size in sizes):
                cells = []
                for size in sizes:
                    entry = entries.get((name, size))
                    cells.append("" if not entry else f"{entry['result']}, {entry['seconds']:.0f} s"
                                 + (f", {entry['browser_mb']} MB, {entry['left_mb']} MB left"
                                    if entry.get("browser_mb") else "")
                                 + (", after a pause" if entry["pauses"] else "")
                                 + (f" ({entry['note']})" if entry["note"] else ""))
                lines.append(f"| {name} | " + " | ".join(cell.replace("|", "/") for cell in cells) + " |")
    lines += ["", "A pause: on phones with 1 GB of memory, Chrome stops a page that uses more than about 140 MB, and asks "
              "“Show original content?”. Show starts the tool again, and Chrome then leaves the site alone.", "",
              "MB is the most memory the browser had for itself, and MB left is the least the phone had free, looked at twice "
              "a second."]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build", type=Path, nargs="?")
    parser.add_argument("--size", choices=SIZES, action="append")
    parser.add_argument("--tools", help=f"only these, with commas between: {', '.join(TOOLS)}")
    parser.add_argument("--slow", type=int, default=1, help="how many times slower to make the page's main thread")
    parser.add_argument("--limit", type=int, default=240, help="seconds for each tool")
    parser.add_argument("--computer", metavar="CHROME", help="use this Chrome on the computer in place of the phone")
    parser.add_argument("--results", type=Path, default=Path("results/results.json"))
    parser.add_argument("--sum-up", nargs="+", metavar="FILE", help="only make a table from results")
    options = parser.parse_args()
    if options.sum_up:
        print(sum_up(options.sum_up))
        return
    tools = [name.strip() for name in options.tools.split(",")] if options.tools else list(TOOLS)
    if unknown := set(tools) - set(TOOLS):
        parser.error(f"no such tool: {', '.join(sorted(unknown))}")
    device = Computer(options.computer) if options.computer else Phone()
    options.results.parent.mkdir(parents=True, exist_ok=True)
    font = options.build / "bentopdf/fonts/ocr/NotoSans-Regular.ttf"
    run = {"device": device.describe(), "results": []}
    print(run["device"], flush=True)
    with Server(options.build, PORT), tempfile.TemporaryDirectory() as folder:
        other = Path(folder, "other.pdf")
        other.write_bytes(phone_files.pdf([("Page 1", None)]))
        for size in options.size or SIZES:
            job = Job()
            job.size, (job.original, job.pages, photos) = size, phone_files.make(size, Path(folder), font)
            job.file, job.other, *job.pictures = device.prepare([job.original, other, *photos])
            for name, (_, sizes) in TOOLS.items():
                if size in sizes and name in tools:
                    entry = try_tool(device, name, job, options.slow, options.limit, options.results.parent)
                    run["results"].append(entry)
                    print(f"{name}, {size}: {entry['result']} ({entry['seconds']} s), {entry['pauses']} pauses, "
                          f"{entry.get('browser_mb', '?')} MB, {entry.get('page_mb', '?')} MB in one page, "
                          f"{entry.get('left_mb', '?')} MB left",
                          *entry.get("log", []), sep="\n    ", flush=True)
                    options.results.write_text(json.dumps(run, indent=1, ensure_ascii=False), encoding="utf-8")
    problems = [entry for entry in run["results"] if entry["result"].startswith("test problem")]
    if problems:
        sys.exit(f"::error::The test itself failed for: {', '.join(entry['tool'] for entry in problems)}")


if __name__ == "__main__":
    main()
