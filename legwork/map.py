"""A satellite basemap around the job: stitched imagery tiles (cached on disk), returned with what the browser needs
to place pins. Set LEGWORK_TILES to use another XYZ imagery source; keep its attribution."""
import base64
import io
import math
import os
import urllib.request
from pathlib import Path

from PIL import Image, ImageEnhance

TILES = os.environ.get("LEGWORK_TILES", "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}")
ATTRIB = os.environ.get("LEGWORK_TILES_ATTRIB", "Imagery © Esri, Maxar, Earthstar Geographics")
CACHE = Path(__file__).resolve().parent.parent / "data" / "tiles"


def px(lat, lon, z):
    n = 256 * 2 ** z; s = math.sin(math.radians(lat))
    return (lon + 180) / 360 * n, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n


def tile(z, x, y):
    f = CACHE / f"{z}_{x}_{y}.jpg"
    if not f.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(TILES.format(z=z, x=x, y=y), headers={"User-Agent": "legwork/1.0"})
        f.write_bytes(urllib.request.urlopen(req, timeout=20).read())
    return Image.open(f).convert("RGB")


def basemap(lat, lon, z=15, cols=5, rows=3):
    cx, cy = px(lat, lon, z); tx0, ty0 = int(cx // 256) - cols // 2, int(cy // 256) - rows // 2
    img = Image.new("RGB", (cols * 256, rows * 256))
    for i in range(cols):
        for j in range(rows):
            try: img.paste(tile(z, tx0 + i, ty0 + j), (i * 256, j * 256))
            except Exception: pass
    img = ImageEnhance.Color(img).enhance(0.55); img = ImageEnhance.Brightness(img).enhance(0.72)
    b = io.BytesIO(); img.save(b, "JPEG", quality=84)
    return dict(image="data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode(), z=z, ox=tx0 * 256, oy=ty0 * 256,
                w=cols * 256, h=rows * 256, attribution=ATTRIB)


def place(m, lat, lon):
    x, y = px(lat, lon, m["z"]); return (x - m["ox"]) / m["w"], (y - m["oy"]) / m["h"]
