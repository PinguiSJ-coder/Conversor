"""Genera icono.ico (se ejecuta automáticamente desde build.bat)."""
from PIL import Image, ImageDraw


def make(size=256):
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = size
    d.rounded_rectangle((8, 8, s - 8, s - 8), radius=int(s * 0.2), fill=(37, 99, 235, 255))
    # foto estilizada: sol + montañas
    d.ellipse((s * 0.60, s * 0.20, s * 0.78, s * 0.38), fill=(254, 240, 138, 255))
    d.polygon([(s * .14, s * .74), (s * .38, s * .42), (s * .54, s * .62),
               (s * .66, s * .50), (s * .86, s * .74)], fill=(255, 255, 255, 255))
    # flecha de conversión
    d.rounded_rectangle((s * .14, s * .78, s * .70, s * .84), radius=6, fill=(255, 255, 255, 255))
    d.polygon([(s * .66, s * .70), (s * .86, s * .81), (s * .66, s * .92)], fill=(255, 255, 255, 255))
    return im


if __name__ == "__main__":
    make().save("icono.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icono.ico generado")
