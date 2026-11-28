"""Crea los dos archivos de ejemplo que usa la página en modo real.

- convocatoria_becas_2026.pdf: 3 páginas «escaneadas» (solo imagen, sin texto
  seleccionable), para que Document AI tenga que hacer OCR de verdad.
- infografia_agua_noviembre.jpg: un cartel en imagen, para Cloud Vision.

Uso:  python herramientas/crear_ejemplos.py
Requiere: pip install pillow
"""
import random
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SALIDA = Path(__file__).resolve().parent.parent / "servicio" / "static" / "ejemplos"
FUENTES = Path("/usr/share/fonts/truetype/dejavu")


def fuente(nombre, tam):
    for ruta in (FUENTES / nombre, Path("C:/Windows/Fonts/times.ttf"), Path("/Library/Fonts/Times New Roman.ttf")):
        if ruta.exists():
            return ImageFont.truetype(str(ruta), tam)
    return ImageFont.load_default(size=tam)


PAGINAS = [
    ("H. AYUNTAMIENTO MUNICIPAL\nDIRECCIÓN DE EDUCACIÓN Y CULTURA",
     "CONVOCATORIA DEL PROGRAMA DE BECAS MUNICIPALES PARA EL APROVECHAMIENTO ESCOLAR, EJERCICIO 2026",
     ["Con fundamento en los artículos 3 y 115 de la Constitución Política de los Estados Unidos Mexicanos y en el Reglamento de Apoyos Educativos del Municipio, el H. Ayuntamiento, por conducto de la Dirección de Educación y Cultura, CONVOCA a las y los estudiantes residentes del municipio inscritos en instituciones públicas de nivel secundaria, medio superior y superior, a participar en el proceso de asignación de becas municipales conforme a las siguientes:",
      "BASES",
      "PRIMERA. DEL OBJETO. El presente programa tiene por objeto otorgar un apoyo económico a estudiantes en situación de vulnerabilidad socioeconómica que acrediten un promedio general mínimo de 8.0 en el ciclo escolar inmediato anterior, con la finalidad de favorecer la permanencia y conclusión de sus estudios.",
      "SEGUNDA. DEL MONTO. El apoyo consistirá en una aportación de $1,500.00 (MIL QUINIENTOS PESOS 00/100 M.N.) mensuales, que se entregará durante diez meses del ciclo escolar 2026-2027, mediante transferencia electrónica a la cuenta bancaria que el beneficiario registre a su nombre o, en su caso, a nombre de su madre, padre o tutor."]),
    (None, None,
     ["TERCERA. DE LOS REQUISITOS. Las personas aspirantes deberán presentar en original y copia: I. Solicitud debidamente requisitada en el formato oficial; II. Constancia de estudios vigente expedida por la institución educativa, en la que conste el promedio general obtenido; III. Comprobante de domicilio en el municipio con antigüedad no mayor a tres meses; IV. Clave Única de Registro de Población (CURP) del aspirante y, tratándose de menores de edad, identificación oficial vigente de la madre, padre o tutor.",
      "CUARTA. DE LA PRIORIDAD. Tendrán prioridad en la asignación las personas aspirantes con discapacidad, las que pertenezcan a pueblos o comunidades indígenas y las que residan en localidades con alto grado de marginación, sin que ello exima del cumplimiento de los requisitos establecidos en la base tercera.",
      "QUINTA. DEL REGISTRO. La recepción de documentos se llevará a cabo del lunes 12 al viernes 30 de enero de 2026, en un horario de 9:00 a 15:00 horas, en las oficinas de la Dirección de Educación y Cultura, ubicadas en la planta baja del Palacio Municipal, las cuales cuentan con rampa de acceso y módulo de atención preferente."]),
    (None, None,
     ["SEXTA. DE LOS RESULTADOS. La relación de personas beneficiarias se publicará el día lunes 23 de febrero de 2026 en los estrados del Palacio Municipal y en el portal oficial del Ayuntamiento, identificándose a los beneficiarios únicamente mediante el número de folio asignado al momento del registro.",
      "SÉPTIMA. DE LOS CASOS NO PREVISTOS. Los casos no previstos en la presente convocatoria serán resueltos por el Comité Técnico del Programa, cuyas determinaciones serán inapelables.",
      "Para mayores informes, comunicarse a la Dirección de Educación y Cultura al teléfono 55 0000 0000, extensión 214, en días hábiles.",
      "ATENTAMENTE\nLA DIRECCIÓN DE EDUCACIÓN Y CULTURA"]),
]


def pagina_escaneada(encabezado, titulo, parrafos):
    w, h = 1275, 1650  # carta a 150 ppp
    img = Image.new("L", (w, h), 246)
    d = ImageDraw.Draw(img)
    normal, negrita = fuente("DejaVuSerif.ttf", 25), fuente("DejaVuSerif-Bold.ttf", 26)
    y = 110
    if encabezado:
        for linea in encabezado.split("\n"):
            tw = d.textlength(linea, font=negrita)
            d.text(((w - tw) / 2, y), linea, fill=25, font=negrita)
            y += 38
        y += 30
    if titulo:
        for linea in textwrap.wrap(titulo, 62):
            tw = d.textlength(linea, font=negrita)
            d.text(((w - tw) / 2, y), linea, fill=25, font=negrita)
            y += 38
        y += 30
    for p in parrafos:
        for bloque in p.split("\n"):
            for linea in textwrap.wrap(bloque, 78) or [""]:
                d.text((120, y), linea, fill=30, font=negrita if bloque.isupper() else normal)
                y += 35
        y += 22
    # sello y ruido de escáner
    d.ellipse((930, 1330, 1150, 1550), outline=90, width=6)
    d.text((965, 1420), "RECIBIDO", fill=90, font=negrita)
    rnd = random.Random(7)
    for _ in range(2500):
        x, yy = rnd.randrange(w), rnd.randrange(h)
        d.point((x, yy), fill=rnd.randrange(150, 230))
    img = img.rotate(-0.6, resample=Image.BICUBIC, fillcolor=246).filter(ImageFilter.GaussianBlur(0.5))
    return img.convert("RGB")


def convocatoria():
    paginas = [pagina_escaneada(*p) for p in PAGINAS]
    ruta = SALIDA / "convocatoria_becas_2026.pdf"
    paginas[0].save(ruta, "PDF", resolution=150, save_all=True, append_images=paginas[1:])
    return ruta


def infografia():
    w, h = 1080, 1350
    img = Image.new("RGB", (w, h), (11, 79, 108))
    d = ImageDraw.Draw(img)
    grande, media, chica = fuente("DejaVuSans-Bold.ttf", 120), fuente("DejaVuSans-Bold.ttf", 54), fuente("DejaVuSans.ttf", 38)
    d.rectangle((0, 0, w, 120), fill=(255, 255, 255))
    d.text((60, 32), "ORGANISMO MUNICIPAL DEL AGUA", fill=(11, 79, 108), font=fuente("DejaVuSans-Bold.ttf", 44))
    d.ellipse((620, 220, 1020, 620), fill=(245, 196, 0))
    d.text((690, 330), "50%", fill=(19, 33, 58), font=grande)
    d.text((60, 220), "¡Paga tu", fill="white", font=media)
    d.text((60, 290), "agua anual", fill="white", font=media)
    d.text((60, 360), "y ahorra!", fill="white", font=media)
    lineas = [
        "Descuento del 50% al pagar",
        "todo el año 2027 por adelantado.",
        "",
        "Válido del 1 al 30 de noviembre.",
        "",
        "Cajas del Organismo del Agua:",
        "lunes a viernes de 8 a 15 h",
        "y sábados de 9 a 13 h.",
        "",
        "Lleva tu último recibo.",
    ]
    y = 700
    for linea in lineas:
        d.text((60, y), linea, fill="white", font=chica)
        y += 54
    d.rectangle((0, h - 90, w, h), fill=(245, 196, 0))
    d.text((60, h - 70), "Cuidar el agua es tarea de todas y todos", fill=(19, 33, 58), font=fuente("DejaVuSans-Bold.ttf", 40))
    ruta = SALIDA / "infografia_agua_noviembre.jpg"
    img.save(ruta, "JPEG", quality=85)
    return ruta


if __name__ == "__main__":
    SALIDA.mkdir(parents=True, exist_ok=True)
    for r in (convocatoria(), infografia()):
        print(f"Creado {r} ({r.stat().st_size // 1024} KB)")
