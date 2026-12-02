import os
import qrcode
from PIL import Image, ImageDraw, ImageFont

os.makedirs("qrs_generados", exist_ok=True)

# Formato: (ID, Nombre, Rol, Vigencia: "PERMANENTE" o "YYYY-MM-DD HH:MM")
USUARIOS = [
    ("USR01", "Josue Sifuentes", "Admin", "PERMANENTE"),
    ("USR02", "Marco Galicia", "Admin", "PERMANENTE"),
    ("USR03", "Felipe Gonzalez", "Recepcion", "PERMANENTE"),
]

try:
    font_main = ImageFont.truetype("arial.ttf", 16)
    font_sub = ImageFont.truetype("arial.ttf", 13)
except OSError:
    font_main = ImageFont.load_default()
    font_sub = ImageFont.load_default()

for uid, nombre, rol, vigencia in USUARIOS:
    contenido_qr = f"{uid}|{nombre}|{rol}|{vigencia}"
    linea1 = f"{uid} | {nombre} ({rol})"
    linea2 = f"Vigencia: {vigencia}"

    qr_img = qrcode.make(contenido_qr).convert("RGB")
    w, h = qr_img.size

    lienzo = Image.new("RGB", (w, h + 70), "white")
    lienzo.paste(qr_img, (0, 0))

    draw = ImageDraw.Draw(lienzo)
    b1 = draw.textbbox((0, 0), linea1, font=font_main)
    draw.text(((w - (b1[2] - b1[0])) / 2, h + 8), linea1, fill="black", font=font_main)

    b2 = draw.textbbox((0, 0), linea2, font=font_sub)
    draw.text(((w - (b2[2] - b2[0])) / 2, h + 34), linea2, fill="#333333", font=font_sub)

    archivo = f"qrs_generados/{uid}_{nombre.replace(' ', '_')}.png"
    lienzo.save(archivo)
    print(f"Generado: {archivo}")