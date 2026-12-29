# Changelog

## 0.1.1

- The README and the notes link to the plan in its new place, #9.

## 0.1.0

The first build: BentoPDF 2.8.12 for Faya Spot, at `/bentopdf/` (togetherings-org/plans#66).

- Every tool loads from the box: PyMuPDF, Ghostscript, CoherentPDF, Tesseract for reading scans in 24 languages, and
  the fonts.
- Tools that can't work without HTTPS or the internet are turned off: Office files to PDF, certificate signatures,
  timestamps, and PDF to TIFF.
- Works on phones with Android 8 and 9, where BentoPDF 2.8.12 can't open PDFs.
- Copy buttons and the workflow builder's protect, repair, linearize, and overlay steps work without HTTPS.
- Images to PDF and JPG to PDF work on phones with 1 GB of memory: they load PyMuPDF only for pictures the browser can't
  read.
- On phones, the 19 tools that always load PyMuPDF say that they need 2 GB of memory.
- A page with the source code and licenses, to download from the box.
- An icon for this repository: BentoPDF's own logo, unchanged, on a rounded square.
- A test of the main tools on an emulated phone with little memory and Android 8.1, run by hand.
- The README and the notes no longer plan an Android app of our own, since existing apps work better
  (togetherings-org/plans#66).
