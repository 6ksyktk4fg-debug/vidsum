import os

from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'static', 'icons')
BG = (11, 8, 22)          # #0b0816
CYAN = (34, 211, 238)     # #22d3ee
VIOLET = (167, 139, 250)  # #a78bfa
MAGENTA = (232, 121, 249)  # #e879f9


def _gradient(size):
    g = Image.new('RGBA', (size, size))
    d = ImageDraw.Draw(g)
    for y in range(size):
        t = y / (size - 1)
        if t < 0.5:
            a, b, tt = CYAN, VIOLET, t * 2
        else:
            a, b, tt = VIOLET, MAGENTA, (t - 0.5) * 2
        color = tuple(int(a[i] + (b[i] - a[i]) * tt) for i in range(3)) + (255,)
        d.line([(0, y), (size, y)], fill=color)
    return g


def make(size, name, rounded):
    s = size * 4
    # fond sombre arrondi
    img = Image.new('RGBA', (s, s), (0, 0, 0, 0))
    mask = Image.new('L', (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22) if rounded else 0, fill=255)
    img.paste(Image.new('RGBA', (s, s), BG + (255,)), (0, 0), mask)

    # « V » en dégradé cyan → violet → magenta
    grad = _gradient(s)
    vmask = Image.new('L', (s, s), 0)
    dv = ImageDraw.Draw(vmask)
    pts = [(s * 0.30, s * 0.28), (s * 0.50, s * 0.72), (s * 0.70, s * 0.28)]
    dv.line(pts, fill=255, width=int(s * 0.13), joint='curve')
    img.paste(grad, (0, 0), vmask)

    img = img.resize((size, size), Image.LANCZOS)
    if not rounded:
        img = img.convert('RGB')
    img.save(os.path.join(OUT, name))


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    make(192, 'icon-192.png', True)
    make(512, 'icon-512.png', True)
    make(180, 'apple-touch-icon.png', False)
    print('Icônes générées dans', os.path.abspath(OUT))
