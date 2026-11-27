# subsnip logo: a subscription price tag snipped in half, Frutiger Aero style.
# Run to regenerate logo.png / logo-128.png.
import os
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
S = 4; W = 512 * S
FONT = "/usr/share/fonts/noto/NotoSans-ExtraBold.ttf"
HERE = os.path.dirname(os.path.abspath(__file__))
def s(*v): return [round(x * S) for x in v]

def vgrad(top, bottom, y0=0, y1=512):
    """Full-canvas vertical gradient from top colour (at y0) to bottom colour (at y1)."""
    g = Image.new("RGBA", (W, W)); d = ImageDraw.Draw(g)
    for y in range(W):
        t = min(max((y / S - y0) / (y1 - y0), 0), 1)
        d.line((0, y, W, y), fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return g

def shape(draw_fn):
    m = Image.new("L", (W, W), 0); draw_fn(ImageDraw.Draw(m)); return m

def fill(mask, img):
    out = img.copy(); out.putalpha(ImageChops.multiply(img.getchannel("A"), mask)); return out

# background: aqua sky gradient, glossy top highlight, bubbles
icon = shape(lambda d: d.rounded_rectangle((0, 0, W - 1, W - 1), radius=112 * S, fill=255))
out = fill(icon, vgrad((120, 214, 255, 255), (10, 110, 200, 255)))
gloss = shape(lambda d: d.ellipse(s(-120, -330, 632, 250), fill=255))
gloss = ImageChops.multiply(gloss, vgrad((150,) * 3 + (255,), (12,) * 3 + (255,), 0, 250).getchannel("R"))
out.alpha_composite(fill(ImageChops.multiply(gloss, icon), Image.new("RGBA", (W, W), (255, 255, 255, 255))))
bub = Image.new("RGBA", (W, W), (0, 0, 0, 0)); d = ImageDraw.Draw(bub)
for x, y, r in [(70, 420, 26), (118, 462, 12), (440, 400, 18), (412, 452, 9), (456, 92, 10)]:
    d.ellipse(s(x - r, y - r, x + r, y + r), fill=(255, 255, 255, 40), outline=(255, 255, 255, 150), width=2 * S)
    d.ellipse(s(x - r * .55, y - r * .7, x - r * .05, y - r * .3), fill=(255, 255, 255, 170))
out.alpha_composite(bub)

# tag: pearly white with a glass highlight on its top half
tag_mask = shape(lambda d: (d.rounded_rectangle(s(150, 166, 436, 346), radius=28 * S, fill=255),
                            d.polygon(s(76, 256, 172, 166, 172, 346), fill=255),
                            d.ellipse(s(128, 240, 160, 272), fill=0)))
tag = fill(tag_mask, vgrad((255, 255, 255, 255), (200, 225, 242, 255), 166, 346))
shine = ImageChops.multiply(tag_mask, shape(lambda d: d.rounded_rectangle(s(90, 170, 432, 254), radius=24 * S, fill=110)))
tag.alpha_composite(fill(shine, Image.new("RGBA", (W, W), (255, 255, 255, 255))))
td = ImageDraw.Draw(tag)
ink = (8, 70, 140, 255)
td.text((300 * S, 236 * S), "$9.99", font=ImageFont.truetype(FONT, 78 * S), fill=ink, anchor="mm")
td.text((300 * S, 302 * S), "/ month", font=ImageFont.truetype(FONT, 34 * S), fill=ink, anchor="mm")

def half(poly, angle, center, shift):
    m = shape(lambda d: d.polygon(s(*poly), fill=255))
    return fill(m, tag).rotate(angle, resample=Image.BICUBIC, center=tuple(s(*center)), translate=tuple(s(*shift)))

layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
layer.alpha_composite(half((0, 0, 326, 0, 176, 512, 0, 512), 8, (200, 256), (-16, 12)))
layer.alpha_composite(half((336, 0, 512, 0, 512, 512, 186, 512), -8, (320, 256), (16, -12)))
shadow = Image.new("RGBA", (W, W), (0, 40, 90, 0))
shadow.putalpha(layer.getchannel("A").point(lambda a: a * 0.5))
out.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12 * S)), (0, 12 * S))
out.alpha_composite(layer)

# snip sparks with a soft glow
sp = Image.new("RGBA", (W, W), (0, 0, 0, 0)); d = ImageDraw.Draw(sp)
for x1, y1, x2, y2 in [(318, 132, 334, 104), (300, 128, 300, 98), (336, 146, 362, 130)]:
    d.line(s(x1, y1, x2, y2), fill=(255, 255, 255, 255), width=8 * S)
out.alpha_composite(sp.filter(ImageFilter.GaussianBlur(6 * S)))
out.alpha_composite(sp)

img = out.resize((512, 512), Image.LANCZOS)
img.save(os.path.join(HERE, "logo.png"))
img.resize((128, 128), Image.LANCZOS).save(os.path.join(HERE, "logo-128.png"))
