"""Made-up PDFs and pictures for tests/phone.py, in the sizes people have on their phones."""
import io
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont

WORDS = "Rice, salt, oil, and soap are sold at the market in the middle of town, every day but Sunday."


@lru_cache(maxsize=None)
def photo(number, width, height, quality):
    """A JPEG that's as hard to compress as a photo: soft shapes with grain. Each number gives a different one."""
    rough = Image.effect_noise((40, 30), 90).resize((width, height), Image.Resampling.BICUBIC)
    grain = Image.effect_noise((width // 2, height // 2), 14).resize((width, height), Image.Resampling.BILINEAR)
    light = ImageChops.add(rough, grain, scale=2, offset=20 + 3 * number)
    colors = [ImageChops.offset(light, 37 * number * part, 91 * part) for part in range(3)]
    file = io.BytesIO()
    Image.merge("RGB", colors).save(file, "JPEG", quality=quality)
    return file.getvalue()


def scan(page, font):
    """A page of A4 paper at 200 dots per inch with 20 lines of text, as a JPEG."""
    picture = Image.new("L", (1654, 2339), 250)
    draw, letters = ImageDraw.Draw(picture), ImageFont.truetype(str(font), 34)
    for line in range(20):
        draw.text((130, 200 + 95 * line), f"Page {page} line {line + 1}. {WORDS[:66]}", fill=20, font=letters)
    file = io.BytesIO()
    picture.save(file, "JPEG", quality=80)
    return file.getvalue()


def pdf(pages):
    """A PDF from pages of (line of text or None, JPEG or None). A page with text has 15 more lines, and the first one
    has a text field called "name". A page without text is all picture, like a scan."""
    count = len(pages)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [4 0 R] /NeedAppearances true /DA (/F1 14 Tf 0 g) "
        b"/DR << /Font << /F1 3 0 R >> >> >> >>",
        f"<< /Type /Pages /Count {count} /Kids [{' '.join(f'{5 + 3 * i} 0 R' for i in range(count))}] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Annot /Subtype /Widget /FT /Tx /T (name) /V () /DA (/F1 14 Tf 0 g) /Rect [72 650 372 680] "
        b"/P 5 0 R /F 4 >>",
    ]
    for i, (text, picture) in enumerate(pages):
        draw = ""
        if text:
            draw = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET\n"
            draw += "".join(f"BT /F1 11 Tf 72 {620 - 16 * line} Td ({WORDS[:70]}) Tj ET\n" for line in range(15))
        if picture:
            draw += "q 451 0 0 338 72 30 cm /Im Do Q" if text else "q 595 0 0 842 0 0 cm /Im Do Q"
            width, height = Image.open(io.BytesIO(picture)).size
            colors = Image.open(io.BytesIO(picture)).mode.replace("L", "Gray")
            image = (f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace /Device{colors} "
                     f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(picture)} >>\nstream\n").encode()
            image += picture + b"\nendstream"
        else:
            image = b"null"
        annotations = "/Annots [4 0 R]" if i == 0 and text else ""
        drawn = f"/XObject << /Im {7 + 3 * i} 0 R >>" if picture else ""
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {6 + 3 * i} 0 R "
            f"/Resources << /Font << /F1 3 0 R >> {drawn} >> {annotations} >>".encode(),
            f"<< /Length {len(draw)} >>\nstream\n{draw}\nendstream".encode(),
            image,
        ]
    file, offsets = io.BytesIO(), []
    file.write(b"%PDF-1.7\n")
    for number, body in enumerate(objects, 1):
        offsets.append(file.tell())
        file.write(b"%d 0 obj\n%b\nendobj\n" % (number, body))
    start = file.tell()
    file.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    file.write(b"".join(b"%010d 00000 n \n" % offset for offset in offsets))
    file.write(b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start))
    return file.getvalue()


def make(size, folder, font):
    """Writes a size's files: a PDF, and pictures. Returns the PDF, its number of pages, and the pictures."""
    if size == "small":  # 3 pages of text.
        pictures, pages = [photo(1, 1600, 1200, 75)], [(f"Page {i + 1}", None) for i in range(3)]
    elif size == "medium":  # 50 pages with a small picture on each.
        pictures = [photo(i, 1600, 1200, 75) for i in range(10)]
        pages = [(f"Page {i + 1}", photo(i, 960, 720, 84)) for i in range(50)]
    elif size == "large":  # 12 photos from a 12-megapixel camera.
        pictures = [photo(i, 4000, 3000, 88) for i in range(12)]
        pages = [(f"Page {i + 1}", picture) for i, picture in enumerate(pictures)]
    else:  # "scan-1" and "scan-5".
        pictures, pages = [], [(None, scan(i + 1, font)) for i in range(int(size.split("-")[1]))]
    document = folder / f"{size}.pdf"
    document.write_bytes(pdf(pages))
    files = []
    for i, picture in enumerate(pictures):
        files.append(folder / f"{size}-{i + 1}.jpg")
        files[-1].write_bytes(picture)
    return document, len(pages), files
