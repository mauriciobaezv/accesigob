"""Índice de legibilidad Fernández Huerta para textos en español.

L = 206.84 - 0.60 * P - 1.02 * F
  P = sílabas por cada 100 palabras
  F = oraciones por cada 100 palabras

Escala aproximada: 0-30 muy difícil, 30-50 difícil, 50-60 algo difícil,
60-70 normal, 70-80 algo fácil, 80-90 fácil, 90-100 muy fácil.
"""
import re

_FUERTES = set("aeoáéóíú")   # í y ú con tilde rompen el diptongo (hiato)
_VOCALES = set("aeiouáéíóúü")
_PALABRA = re.compile(r"[a-záéíóúüñ]+", re.IGNORECASE)


def silabas(palabra: str) -> int:
    """Cuenta sílabas con una regla de núcleos vocálicos (diptongos y hiatos)."""
    p = palabra.lower()
    # La «u» muda de que/qui/gue/gui no forma sílaba
    p = re.sub(r"(?<=[qg])u(?=[eiéí])", "", p)
    total = 0
    previa = None
    for ch in p:
        if ch in _VOCALES:
            if previa is None:
                total += 1
            elif previa in _FUERTES and ch in _FUERTES:
                total += 1  # hiato: dos vocales fuertes juntas
            previa = ch
        else:
            previa = None
    # «y» final suena como vocal (hoy, ley) pero no suma sílaba nueva
    return max(1, total)


def oraciones(texto: str) -> int:
    partes = [s for s in re.split(r"[.!?¡¿;:\n]+", texto) if _PALABRA.search(s)]
    return max(1, len(partes))


def fernandez_huerta(texto: str) -> float:
    palabras = _PALABRA.findall(texto)
    if not palabras:
        return 0.0
    n = len(palabras)
    p = sum(silabas(w) for w in palabras) * 100 / n
    f = oraciones(texto) * 100 / n
    valor = 206.84 - 0.60 * p - 1.02 * f
    return round(max(0.0, min(100.0, valor)), 1)


def nivel(valor: float) -> str:
    for limite, nombre in ((30, "muy difícil"), (50, "difícil"), (60, "algo difícil"),
                           (70, "normal"), (80, "algo fácil"), (90, "fácil")):
        if valor < limite:
            return nombre
    return "muy fácil"
