from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


root = Path(__file__).resolve().parents[1] / "rendered_cvae_v3"
paths = sorted(root.glob("page-*.png"))
thumb_w = 420
margin = 24
label_h = 34
thumbs = []
for path in paths:
    image = Image.open(path).convert("RGB")
    height = round(image.height * thumb_w / image.width)
    image = image.resize((thumb_w, height))
    thumbs.append((path.name, image))
rows = (len(thumbs) + 2) // 3
cell_h = max(image.height for _, image in thumbs) + label_h
sheet = Image.new("RGB", (margin * 4 + thumb_w * 3, margin * (rows + 1) + cell_h * rows), "#d9dde2")
draw = ImageDraw.Draw(sheet)
for index, (name, image) in enumerate(thumbs):
    row, col = divmod(index, 3)
    x = margin + col * (thumb_w + margin)
    y = margin + row * (cell_h + margin)
    draw.text((x, y), name, fill="#1d2733")
    sheet.paste(image, (x, y + label_h))
sheet.save(root / "contact-sheet.png")
