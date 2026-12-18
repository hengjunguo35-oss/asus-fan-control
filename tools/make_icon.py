import math, os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter
out_dir = str(Path(__file__).resolve().parents[1] / 'assets')
os.makedirs(out_dir, exist_ok=True)
S = 1024
img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((64, 64, S-64, S-64), radius=210, fill=(10, 22, 42, 255))
d.rounded_rectangle((78, 78, S-78, S-78), radius=198, outline=(30, 64, 120, 255), width=6)
glow = Image.new('RGBA', (S, S), (0, 0, 0, 0))
gd = ImageDraw.Draw(glow)
gd.ellipse((170, 170, S-170, S-170), fill=(14, 116, 144, 170))
glow = glow.filter(ImageFilter.GaussianBlur(70))
img = Image.alpha_composite(img, glow)
d = ImageDraw.Draw(img)
cx = cy = S / 2
base = [(70, 28), (118, -86), (268, -126), (346, -46), (304, 62), (190, 104), (112, 78)]
colors = [(56, 189, 248, 255), (14, 165, 233, 255), (56, 189, 248, 255), (14, 165, 233, 255)]
for i in range(4):
    ang = math.radians(i * 90 - 20)
    pts = []
    for x, y in base:
        xs = x * 0.95; ys = y * 0.95
        xr = xs * math.cos(ang) - ys * math.sin(ang)
        yr = xs * math.sin(ang) + ys * math.cos(ang)
        pts.append((cx + xr, cy + yr))
    d.polygon(pts, fill=colors[i])
    hl = []
    for x, y in [(130, -30), (210, -84), (292, -70)]:
        xs = x * 0.95; ys = y * 0.95
        xr = xs * math.cos(ang) - ys * math.sin(ang)
        yr = xs * math.sin(ang) + ys * math.cos(ang)
        hl.append((cx + xr, cy + yr))
    d.line(hl, fill=(186, 230, 253, 180), width=10, joint='curve')
d.ellipse((cx-128, cy-128, cx+128, cy+128), fill=(224, 242, 254, 255))
d.ellipse((cx-78, cy-78, cx+78, cy+78), fill=(14, 116, 144, 255))
d.ellipse((cx-30, cy-30, cx+30, cy+30), fill=(8, 47, 73, 255))
img.save(os.path.join(out_dir, 'logo.png'))
img.resize((256, 256), Image.LANCZOS).save(os.path.join(out_dir, 'app.ico'), sizes=[(256,256),(128,128),(64,64),(48,48),(32,32),(16,16)])
print('saved assets to', out_dir)
