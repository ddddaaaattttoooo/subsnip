# subsnip logo: a subscription card snipped in half. Same geometry as assets/logo.svg.
import os
from PIL import Image, ImageDraw
S = 4; W = 512 * S
BG, CARD = (15, 15, 15, 255), (242, 242, 242, 255)
def s(*v): return [x * S for x in v]

card = Image.new("RGBA", (W, W), (0, 0, 0, 0))
d = ImageDraw.Draw(card)
d.rounded_rectangle(s(96, 166, 416, 346), radius=26 * S, fill=CARD)
d.rounded_rectangle(s(132, 204, 186, 246), radius=8 * S, fill=BG)            # chip
d.polygon(s(334, 222, 334, 290, 390, 256), fill=BG)                        # play button
for x in (132, 210, 288):
    d.rounded_rectangle(s(x, 290, x + 62, 302), radius=6 * S, fill=BG)       # card number

def half(poly, angle, center, shift):
    m = Image.new("L", (W, W), 0); ImageDraw.Draw(m).polygon(s(*poly), fill=255)
    h = Image.new("RGBA", (W, W), (0, 0, 0, 0)); h.paste(card, mask=m)
    return h.rotate(angle, resample=Image.BICUBIC, center=tuple(s(*center)), translate=tuple(s(*shift)))

out = Image.new("RGBA", (W, W), (0, 0, 0, 0))
ImageDraw.Draw(out).rounded_rectangle((0, 0, W - 1, W - 1), radius=112 * S, fill=BG)
out.alpha_composite(half((0, 0, 326, 0, 176, 512, 0, 512), 8, (200, 256), (-16, 12)))
out.alpha_composite(half((336, 0, 512, 0, 512, 512, 186, 512), -8, (320, 256), (16, -12)))
d = ImageDraw.Draw(out)
for x1, y1, x2, y2 in [(318, 132, 334, 104), (300, 128, 300, 98), (336, 146, 362, 130)]:   # snip sparks
    d.line(s(x1, y1, x2, y2), fill=CARD, width=8 * S)
img = out.resize((512, 512), Image.LANCZOS)
img.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.png"))
img.resize((128, 128), Image.LANCZOS).save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo-128.png"))
