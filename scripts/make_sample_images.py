"""Draws the pictures in sample/images: screenshots, diagrams and a chart about Nimbus."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent.parent / "sample" / "images"
INK, GREY, BLUE, PALE = "#1f282d", "#6b7780", "#2f49b8", "#e6ebfa"


def font(size):
    return ImageFont.load_default(size)


def page(width, height, color="white"):
    image = Image.new("RGB", (width, height), color)
    return image, ImageDraw.Draw(image)


def centered(d, box, text, size=24, fill=INK):
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    d.multiline_text((x, y), text, fill, font(size), "mm", align="center")


def box(d, at, text, fill=PALE, size=24):
    d.rounded_rectangle(at, 12, fill, BLUE, 3)
    centered(d, at, text, size)


def arrow(d, *points, label="", at=None):
    d.line(points, INK, 3)
    (x0, y0), (x, y) = points[-2:]
    s = 11
    if y == y0:
        k = -s if x > x0 else s
        d.polygon([(x, y), (x + k, y - s / 1.5), (x + k, y + s / 1.5)], INK)
    else:
        k = -s if y > y0 else s
        d.polygon([(x, y), (x - s / 1.5, y + k), (x + s / 1.5, y + k)], INK)
    if label:
        d.text(at, label, GREY, font(22))


def login():
    im, d = page(1100, 720, "#eef1f5")
    d.rectangle((0, 0, 1100, 56), BLUE)
    d.text((24, 14), "Nimbus Employee Portal", "white", font(24))
    d.rounded_rectangle((330, 120, 770, 640), 14, "white", "#cfd6dd", 2)
    centered(d, (330, 140, 770, 200), "Sign in", 34)
    for y, label, hint in ((220, "Work email", "name@nimbus.example"), (330, "Password", "********")):
        d.text((370, y), label, INK, font(20))
        d.rounded_rectangle((370, y + 32, 730, y + 80), 6, "white", "#9aa5ae", 2)
        d.text((386, y + 44), hint, GREY, font(20))
    d.rounded_rectangle((370, 450, 730, 502), 6, BLUE)
    centered(d, (370, 450, 730, 502), "Sign in", 22, "white")
    centered(d, (370, 520, 730, 560), "Forgot password?", 20, BLUE)
    centered(d, (330, 575, 770, 625), "Locked out? Call IT on extension 4410", 18, GREY)
    im.save(OUT / "Screenshots" / "portal_login.png")


def error():
    im, d = page(1100, 640, "#f7f7f8")
    d.rectangle((0, 0, 1100, 56), "#24303a")
    d.text((24, 14), "Expense Claims / Claim 20418", "white", font(24))
    d.text((60, 100), "Taxi, client visit in Pune", INK, font(28))
    d.text((60, 150), "Amount: INR 1,860", GREY, font(24))
    d.rounded_rectangle((60, 230, 1040, 440), 10, "#fdecea", "#c0392b", 3)
    d.text((90, 255), "Upload failed", "#c0392b", font(30))
    d.text((90, 310), "Error EXP-507: receipt is larger than 10 MB.", INK, font(26))
    d.text((90, 355), "Reduce the file size and upload the receipt again.", INK, font(24))
    d.rounded_rectangle((60, 490, 240, 545), 6, BLUE)
    centered(d, (60, 490, 240, 545), "Try again", 24, "white")
    im.save(OUT / "Screenshots" / "expense_upload_error.webp", quality=92)


def flowchart():
    im, d = page(1300, 900)
    centered(d, (0, 20, 1300, 80), "Refund approval flow", 36)
    box(d, (500, 100, 800, 180), "Customer asks\nfor a refund")
    d.polygon([(650, 230), (860, 330), (650, 430), (440, 330)], "#fff4c2", BLUE)
    centered(d, (440, 230, 860, 430), "Within 14 days\nand unused?")
    box(d, (950, 290, 1240, 370), "Reject and explain", "#fdecea")
    box(d, (500, 490, 800, 570), "Support lead\napproves")
    box(d, (500, 630, 800, 710), "Finance pays within\n7 working days")
    box(d, (500, 770, 800, 850), "Email the customer", "#e3f4ec")
    arrow(d, (650, 180), (650, 230))
    arrow(d, (860, 330), (950, 330), label="No", at=(885, 298))
    arrow(d, (650, 430), (650, 490), label="Yes", at=(665, 445))
    arrow(d, (650, 570), (650, 630))
    arrow(d, (650, 710), (650, 770))
    im.save(OUT / "Diagrams" / "refund_flow.png")


def architecture():
    im, d = page(1500, 620)
    centered(d, (0, 20, 1500, 80), "Document processing pipeline", 36)
    names = ["Google Drive", "Extract\ntext", "Split into\nchunks", "Embeddings", "Vector\nindex"]
    for i, name in enumerate(names):
        x = 50 + i * 290
        box(d, (x, 160, x + 220, 270), name)
        if i:
            arrow(d, (x - 70, 215), (x, 215))
    box(d, (1210, 420, 1430, 530), "Language\nmodel", "#fff4c2")
    box(d, (630, 420, 850, 530), "Answer with\nsources", "#e3f4ec")
    arrow(d, (1320, 270), (1320, 420), label="best chunks", at=(1185, 330))
    arrow(d, (1210, 475), (850, 475))
    im.save(OUT / "Diagrams" / "architecture.png")


def chart():
    im, d = page(1100, 720)
    centered(d, (0, 20, 1100, 80), "Refund requests per quarter, 2025", 34)
    d.line((120, 600, 1040, 600), INK, 3)
    for value in range(0, 101, 25):
        y = 600 - value * 4.6
        d.line((120, y, 1040, y), "#dde3e8", 1)
        d.text((105, y), str(value), GREY, font(22), "rm")
    for i, (name, value) in enumerate((("Q1", 42), ("Q2", 58), ("Q3", 91), ("Q4", 37))):
        x = 180 + i * 220
        d.rectangle((x, 600 - value * 4.6, x + 130, 599), BLUE)
        centered(d, (x, 600 - value * 4.6 - 40, x + 130, 600 - value * 4.6), str(value), 26)
        centered(d, (x, 610, x + 130, 650), name, 24)
    im.save(OUT / "refunds_chart.jpg", quality=92)


if __name__ == "__main__":
    for draw in (login, error, flowchart, architecture, chart):
        draw()
