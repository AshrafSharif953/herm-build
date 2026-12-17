"""Fixtures for the black-box acceptance pass.

Not product code: it only writes real files into the app's workspace so the app
can be asked about them the way a user would.
"""
import os
import sqlite3
import struct
import sys
import wave
import zipfile

ws = sys.argv[1]
up = os.path.join(ws, "uploads")
os.makedirs(up, exist_ok=True)

# a real one-page PDF with selectable text
pdf = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>endobj
4 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
5 0 obj<</Length 96>>stream
BT /F1 18 Tf 72 720 Td (HERM acceptance invoice) Tj 0 -28 Td (Total: 42 units, due 2027-01-15) Tj ET
endstream
endobj
trailer<</Root 1 0 R>>
"""
open(os.path.join(up, "acceptance.pdf"), "wb").write(pdf)

# a real DOCX: minimal but valid OOXML
doc = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
    "<w:p><w:r><w:t>HERM acceptance document. The quarterly total is 42 units.</w:t></w:r></w:p>"
    "<w:p><w:r><w:t>Second line: due on 2027-01-15.</w:t></w:r></w:p>"
    "</w:body></w:document>"
)
ct = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
rels = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    "</Relationships>"
)
with zipfile.ZipFile(os.path.join(up, "acceptance.docx"), "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", ct)
    z.writestr("_rels/.rels", rels)
    z.writestr("word/document.xml", doc)

# a real PNG with text on it, for OCR
try:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (640, 200), "white")
    draw = ImageDraw.Draw(img)
    font = None
    for name in ("arial.ttf", "segoeui.ttf", "calibri.ttf"):
        path = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name)
        if os.path.exists(path):
            font = ImageFont.truetype(path, 64)
            break
    draw.text((20, 60), "TOTAL 42", fill="black", font=font)
    img.save(os.path.join(up, "acceptance.png"))
except Exception as exc:  # noqa: BLE001
    print("png fixture failed:", exc)

# a real HTML page with a table
open(os.path.join(up, "acceptance.html"), "w", encoding="utf-8").write(
    """<!doctype html><html><head><title>Acceptance</title></head><body>
<h1>Quarterly report</h1>
<table><tr><th>product</th><th>units</th><th>revenue</th></tr>
<tr><td>alpha</td><td>10</td><td>100</td></tr>
<tr><td>beta</td><td>20</td><td>300</td></tr>
<tr><td>gamma</td><td>5</td><td>75</td></tr></table></body></html>"""
)

# a real WAV, for media metadata
with wave.open(os.path.join(up, "sample.wav"), "w") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(b"".join(struct.pack("<h", 3000 if i % 100 < 50 else -3000) for i in range(16000)))

# a real SQLite database and a CSV
db = sqlite3.connect(os.path.join(up, "sales.db"))
db.execute("create table sales(product text, units int, revenue real)")
db.executemany(
    "insert into sales values (?,?,?)",
    [("alpha", 10, 100.0), ("beta", 20, 300.0), ("gamma", 5, 75.0)],
)
db.commit()
db.close()
open(os.path.join(up, "sales.csv"), "w", encoding="utf-8").write(
    "product,units,revenue\nalpha,10,100\nbeta,20,300\ngamma,5,75\n"
)
print("fixtures written to", up)
