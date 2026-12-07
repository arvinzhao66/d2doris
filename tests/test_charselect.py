
from PIL import Image
from core import roi, config
import glob

from core.config import DATA_DIR

slot = 1

p = sorted(glob.glob(f"{DATA_DIR}/grab_s{slot}_*.png"))[-1]
img = Image.open(p)
print(f"--- slot{slot} {p} size={img.size} mode={img.mode}")
for k in config.CHARSELECT_ROIS:
    g = roi.crop_roi(img, k)
    gs = None if g is None else (g.size if hasattr(g, "size") else g.shape)
    try:
        s, info = roi.match_one(slot, k, g)
    except Exception as e:
        s, info = f"EXC {e!r}", None
    print(f"  {k:22s} crop={gs} s={s} info={info}")

