"""Small made-up PDFs for the browser tests."""
import io

from PIL import Image, ImageDraw, ImageFont


def text_pdf(pages, form=False, extra=""):
    """A PDF with one line of text on each page, and a text field on the first when it's a form. extra: PDF drawing
    instructions for every page."""
    count = len(pages)
    fields = "/AcroForm << /Fields [4 0 R] /NeedAppearances true /DA (/F1 14 Tf 0 g) /DR << /Font << /F1 3 0 R >> >> >>"
    objects = [
        f"<< /Type /Catalog /Pages 2 0 R {fields if form else ''} >>",
        f"<< /Type /Pages /Count {count} /Kids [{' '.join(f'{5 + 2 * i} 0 R' for i in range(count))}] >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        "<< /Type /Annot /Subtype /Widget /FT /Tx /T (name) /V () /DA (/F1 14 Tf 0 g) /Rect [72 600 372 630] /P 5 0 R "
        "/F 4 >>",
    ]
    for i, text in enumerate(pages):
        content = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET {extra}"
        annotations = "/Annots [4 0 R]" if form and i == 0 else ""
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {6 + 2 * i} 0 R "
                       f"/Resources << /Font << /F1 3 0 R >> >> {annotations} >>")
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
    data, offsets = b"%PDF-1.7\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    start = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{offset:010} 00000 n \n".encode() for offset in offsets)
    return data + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()


def table_pdf(rows):
    """A page with a ruled table."""
    width, height, left, top = 150, 40, 72, 600
    draw = []
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            x, y = left + c * width, top - (r + 1) * height
            draw.append(f"{x} {y} {width} {height} re S BT /F1 14 Tf {x + 8} {y + 14} Td ({text}) Tj ET")
    return text_pdf(["Prices"], extra=" ".join(draw))


def scan_pdf(text, font):
    """A page that's only a picture of words, like a scan."""
    page = Image.new("L", (1240, 700), 255)
    ImageDraw.Draw(page).multiline_text((100, 100), text, fill=0, font=ImageFont.truetype(str(font), 60), spacing=30)
    file = io.BytesIO()
    page.convert("RGB").save(file, "PDF", resolution=150)
    return file.getvalue()


def picture_pdf():
    """A page with a large picture, for making smaller."""
    picture = Image.effect_noise((1600, 1600), 60).convert("RGB")
    file = io.BytesIO()
    picture.save(file, "PDF", resolution=200, quality=95)
    return file.getvalue()
