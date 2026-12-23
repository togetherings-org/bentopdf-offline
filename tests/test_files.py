"""Checks that patches/, builds/, and extras.json still fit the BentoPDF release in bentopdf.json.

    python3 -m unittest discover -s tests -p 'test_*.py'

It gets that release (its source only, no npm packages) into work/, as tools/build.py does. Needs git and Node 24.
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402

POLYFILL_CHECK = """
for (const name of ['toHex', 'toBase64']) delete Uint8Array.prototype[name];
for (const name of ['fromHex', 'fromBase64']) delete Uint8Array[name];
await import(process.argv[1]);
const same = (a, b) => { if (String(a) !== String(b)) throw new Error(`${a} is not ${b}`); };
for (const length of [0, 1, 2, 3, 255, 100000]) {
  const bytes = Uint8Array.from({ length }, (_, i) => (i * 7) % 256);
  const node = Buffer.from(bytes);
  same(bytes.toHex(), node.toString('hex'));
  same(bytes.toBase64(), node.toString('base64'));
  same(bytes.toBase64({ alphabet: 'base64url', omitPadding: true }), node.toString('base64url'));
  same(Uint8Array.fromHex(bytes.toHex().toUpperCase()), bytes);
  same(Uint8Array.fromBase64(bytes.toBase64()), bytes);
  same(Uint8Array.fromBase64(node.toString('base64url'), { alphabet: 'base64url' }), bytes);
}
for (const bad of [() => Uint8Array.fromHex('abc'), () => Uint8Array.fromHex('zz'), () => Uint8Array.fromBase64('*')]) {
  let error;
  try { bad(); } catch (caught) { error = caught; }
  if (!(error instanceof SyntaxError)) throw new Error('bad text was accepted');
}
"""


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = build.read_json(ROOT / "bentopdf.json")
        cls.extras = build.read_json(ROOT / "extras.json")
        # Beside the copy that tools/build.py uses, so a build that's running isn't disturbed.
        cls.source = ROOT / "work" / f"test-bentopdf-{cls.release['version']}"
        cls.source.parent.mkdir(exist_ok=True)
        build.get_source(cls.release, cls.source)
        build.apply_patches(cls.source)

    def read(self, path):
        return (self.source / path).read_text(encoding="utf-8")

    def places(self):
        places = {}
        for package in self.extras["packages"]:
            for wanted, where in package["files"].items():
                for place in [where] if isinstance(where, str) else where:
                    places[place + ("" if wanted.endswith("/") or not place.endswith("/") else Path(wanted).name)] = \
                        package
        for font in self.extras["fonts"]["files"]:
            places[font["to"] + font["url"].rsplit("/", 1)[1]] = font
        return places

    def test_version(self):
        self.assertEqual(json.loads(self.read("package.json"))["version"], self.release["version"])
        self.assertRegex((ROOT / "VERSION").read_text(), r"^\d+\.\d+\.\d+\n$")
        self.assertIn(f"## {(ROOT / 'VERSION').read_text().strip()}\n", (ROOT / "CHANGELOG.md").read_text())

    def test_tools_turned_off_exist(self):
        for settings in (ROOT / "builds").glob("*.json"):
            for tool in build.read_json(settings)["disabled_tools"]:
                self.assertTrue((self.source / f"src/pages/{tool}.html").exists(), tool)

    def test_every_tool_that_needs_libreoffice_is_off(self):
        off = build.read_json(ROOT / "builds/box.json")["disabled_tools"]
        for page in (self.source / "src/js/logic").glob("*-page.ts"):
            if "libreoffice-loader" in page.read_text(encoding="utf-8"):
                self.assertIn(page.stem.removesuffix("-page"), off)

    def test_versions_are_the_ones_bentopdf_uses(self):
        versions = {package["name"]: package["version"] for package in self.extras["packages"]}
        provider = self.read("src/js/utils/wasm-provider.ts")
        for name in ("@bentopdf/pymupdf-wasm", "@bentopdf/gs-wasm", "coherentpdf"):
            self.assertIn(f"/npm/{name}@{versions[name]}/", provider)
        locked = json.loads(self.read("package-lock.json"))["packages"]
        for name in ("tesseract.js", "tesseract.js-core"):
            self.assertEqual(locked[f"node_modules/{name}"]["version"], versions[name])

    def test_fonts_are_the_ones_bentopdf_asks_for(self):
        places = self.places()
        for name in re.findall(r"githack\.com/\S+/([\w-]+\.[ot]tf)'", self.read("src/js/config/font-mappings.ts")):
            self.assertIn(f"fonts/ocr/{name}", places)
        for path in re.findall(r"'(fonts-\w+@\S+?\.[ot]tf)'", self.read("src/js/config/editor-fonts.ts")):
            self.assertIn(f"fonts/editor/{path}", places)

    def test_older_phones(self):
        polyfill = self.source / "src/js/utils/base64-hex-polyfill.ts"
        subprocess.run(["node", "--input-type=module", "-e", POLYFILL_CHECK, polyfill.as_uri()], check=True)
        for entry in ("src/js/main.ts", "src/js/pdf.worker.ts"):
            self.assertIn("base64-hex-polyfill", self.read(entry))


if __name__ == "__main__":
    unittest.main()
