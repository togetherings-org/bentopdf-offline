# <img src="icon.svg" alt="" width="32" height="32"> BentoPDF offline

A build of [BentoPDF](https://github.com/alam00000/bentopdf) that works with no internet and without HTTPS, for
[Faya Spot](https://github.com/togetherings-org/faya-spot) and other servers on a local network. People merge, split,
edit, sign, and fill in PDFs in their own browser, and their files never leave their device.

[Download](https://github.com/togetherings-org/bentopdf-offline/releases) · [What's next](https://faya.games/plans/#bentopdf-offline)

**This is Togetherings' own build, not the official app.** BentoPDF is made by
[alam00000 and contributors](https://github.com/alam00000/bentopdf). Problems with this build belong
[here](https://github.com/togetherings-org/bentopdf-offline/issues), not with them.

The plan is in [plans#66](https://github.com/togetherings-org/plans/issues/66). An Android app and a download for
computers may come later, from this repository too.

## What's different from BentoPDF

- **Nothing comes from the internet.** BentoPDF normally loads some of its tools while people use them. Here they're part
  of the build: PyMuPDF, Ghostscript, CoherentPDF, Tesseract for reading scans, and the fonts.
- **Older phones can open PDFs.** Android 8 and 9 stop at Chrome 138, which lacks something BentoPDF's PDF reader needs.
- **Pictures become a PDF on phones with 1 GB of memory.** Images to PDF and JPG to PDF no longer load PyMuPDF, which
  takes over 500 MB, unless a picture is of a type the browser can't read, such as TIFF, JP2, or PSD.
- **19 tools say on phones that they need 2 GB of memory,** such as PDF to Word. They always load PyMuPDF.
- **It works on plain HTTP.** Browsers turn some things off without HTTPS. We fill in what copying and the workflow
  builder need, and turn off the tools that can't work:
  - Office files to PDF (Word, Excel, PowerPoint, OpenDocument, RTF, Publisher, Visio, Pages, WordPerfect, and Works)
  - Signing with a certificate. Drawn, typed, and uploaded signatures work.
  - Timestamps, which need the internet
  - PDF to TIFF
- **A page with the source code and licenses,** to download from the box itself.

All 24 of BentoPDF's languages are included, and reading scans works in each of them.

## Using it

Each [release](https://github.com/togetherings-org/bentopdf-offline/releases) has
`bentopdf-offline-box-<version>.tar.xz` and its checksum in `SHA256SUMS`. Inside are:

- `bentopdf/`, the files to serve at `/bentopdf/`. That address is built in.
- `nginx.conf`, the settings for nginx ([`nginx/bentopdf.conf`](nginx/bentopdf.conf) here).

It takes about 370 MB once unpacked.

### What the web server needs to do

`nginx.conf` does all this. Put it inside a server section, and set its `root` to the folder that `bentopdf/` is in. For
another web server:

- **Addresses without `.html`:** `/bentopdf/merge-pdf` is `merge-pdf.html`, and `/bentopdf/fr` is `fr/index.html`.
- **File types:** `.js` and `.mjs` as `text/javascript`, and `.wasm` as `application/wasm`. Browsers refuse them otherwise.
- **Compressed copies:** many large files have a `.gz` beside them, to send with `Content-Encoding: gzip` in place of the
  original. The language data, `*.traineddata.gz`, is the exception: send it as it is, without `Content-Encoding`.
- **Caching:** the names in `assets/`, `fonts/`, and `wasm/` change with each version, so browsers can keep those for
  good. Everything else should be checked each time.
- **Content-Security-Policy:** ours has browsers refuse everything that isn't from the same server.

## Building it

Needs Python 3.9 or later, Node 22 or later, git, and xz, and takes about 5 minutes:

```sh
python3 tools/build.py box
```

The result is in `dist/`. How it's put together:

| File | What it is |
|---|---|
| [`bentopdf.json`](bentopdf.json) | The BentoPDF release we build, and its exact commit |
| [`patches/`](patches/) | Our changes to its code, applied in order |
| [`extras.json`](extras.json) | What BentoPDF loads from the internet, with checksums, and where the build puts it |
| [`builds/box.json`](builds/box.json) | The settings of the build for a box: its address, and the tools that are turned off |
| [`tools/build.py`](tools/build.py) | Does it all |

**To move to a newer BentoPDF,** change `bentopdf.json`, then run the unit tests. They say which patches no longer fit,
and which versions in `extras.json` need changing.

## Testing

```sh
python3 -m unittest discover -s tests -p 'test_*.py'            # the patches and settings fit the BentoPDF release
python3 tests/check_build.py dist/bentopdf-offline-box-*/       # the build's files
pip install playwright "pypdf[crypto]" pillow
python3 tests/browser.py dist/bentopdf-offline-box-*/           # the tools, in a browser
```

The browser tests use nginx and our settings for it, on plain HTTP at a name that isn't `localhost`, and the browser can't
reach the internet. GitHub runs them on every pull request, in the newest Chromium and in Chrome 138. They don't replace
trying it on a real box, and on a real phone with little memory.

### On a phone with little memory

The **Phone** workflow tries 16 tools on an emulated phone like a Tecno Pop 3, with 1 GB of memory, Android 8.1, and
Chromium 138, and some of them again with 2 GB. Each tool gets 3 pages of text, 50 pages (about 5 MB), and 12 photos
(about 22 MB), or scans of 1 and 5 pages. To run it, go to **Actions**, then **Phone**, then **Run workflow**, and
name some of the tools there if you don't need all of them. All of them take about 30 minutes. The table is on the run's
page.

It installs Google's Android emulator on GitHub's computer, which accepts the
[Android SDK license](https://developer.android.com/studio/terms). It shows which tools run out of memory, not how fast
they are: the emulator uses the computer's processor, which is many times faster than a cheap phone's.

Chrome asks two things on the way, and the test answers them as people have to:

- **"File can't be downloaded securely":** for each PDF, on plain HTTP. **Keep** saves it.
- **"Show original content?":** on phones with 1 GB, when a page uses more than about 140 MB. **Show** starts the tool
  again.

To check the test itself in Chrome on a computer:

```sh
pip install websocket-client "pypdf[crypto]" pillow
python3 tests/phone.py dist/bentopdf-offline-box-*/ --computer /path/to/chrome
```

## License

[AGPL-3.0](LICENSE), like BentoPDF. The parts that BentoPDF loads have licenses of their own, listed in `extras.json`
and on the build's Source code and licenses page.

The icon is BentoPDF's logo, by alam00000 and contributors, under the same license. The logo is unchanged: we only put it on a
rounded square in place of its circle.

---

Modified by [Togetherings](https://github.com/togetherings-org) for [Faya Spot](https://github.com/togetherings-org/faya-spot).
