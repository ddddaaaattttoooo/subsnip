# subsnip logo: a subscription price tag snipped in half. Run to regenerate logo.png / logo-128.png.
import os
from PIL import Image, ImageDraw, ImageFont
S = 4; W = 512 * S
BG, TAG = (15, 15, 15, 255), (242, 242, 242, 255)
FONT = "/usr/share/fonts/noto/NotoSans-ExtraBold.ttf"
HERE = os.path.dirname(os.path.abspath(__file__))
def s(*v): return [x * S for x in v]

tag = Image.new("RGBA", (W, W), (0, 0, 0, 0))
d = ImageDraw.Draw(tag)
d.rounded_rectangle(s(150, 166, 436, 346), radius=28 * S, fill=TAG)
d.polygon(s(76, 256, 172, 166, 172, 346), fill=TAG)                          # pointed end
d.ellipse(s(128, 240, 160, 272), fill=(0, 0, 0, 0))                           # string hole
d.text((300 * S, 236 * S), "$9.99", font=ImageFont.truetype(FONT, 78 * S), fill=BG, anchor="mm")
d.text((300 * S, 302 * S), "/ month", font=ImageFont.truetype(FONT, 34 * S), fill=BG, anchor="mm")

def half(poly, angle, center, shift):
    m = Image.new("L", (W, W), 0); ImageDraw.Draw(m).polygon(s(*poly), fill=255)
    h = Image.new("RGBA", (W, W), (0, 0, 0, 0)); h.paste(tag, mask=m)
    return h.rotate(angle, resample=Image.BICUBIC, center=tuple(s(*center)), translate=tuple(s(*shift)))

out = Image.new("RGBA", (W, W), (0, 0, 0, 0))
ImageDraw.Draw(out).rounded_rectangle((0, 0, W - 1, W - 1), radius=112 * S, fill=BG)
out.alpha_composite(half((0, 0, 355, 0, 215, 512, 0, 512), 8, (220, 256), (-16, 12)))
out.alpha_composite(half((365, 0, 512, 0, 512, 512, 225, 512), -8, (360, 256), (16, -12)))
d = ImageDraw.Draw(out)
for x1, y1, x2, y2 in [(330, 130, 344, 100), (310, 126, 308, 94), (348, 144, 376, 126)]:   # snip sparks
    d.line(s(x1, y1, x2, y2), fill=TAG, width=8 * S)
img = out.resize((512, 512), Image.LANCZOS)
img.save(os.path.join(HERE, "logo.png"))
img.resize((128, 128), Image.LANCZOS).save(os.path.join(HERE, "logo-128.png"))
