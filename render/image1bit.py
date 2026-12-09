"""Gråtonebilde -> 1-bit (dithering), PNG og rå binærfil (+ valgfri kryptering).

Binærformat (48 000 byte): 800x480, rad for rad fra øverst til venstre,
100 byte per rad, mest signifikante bit er pikselen lengst til venstre,
bit = 1 betyr SVART.

Kryptert format (48 032 byte), brukes når IMAGE_KEY er satt:
  "TRE1" (4) | nonce (12) | AES-256-GCM(ciphertext 48 000 + tag 16)
Nonce = HMAC-SHA256(nøkkel, klartekst)[:12], så likt bilde gir lik fil
(ETag/cache virker) mens ulike bilder aldri gjenbruker nonce.
"""

from __future__ import annotations

import hashlib
import hmac

import numpy as np
from PIL import Image

WIDTH, HEIGHT = 800, 480
MAGIC = b"TRE1"

_BAYER8 = np.array([
    [0, 32, 8, 40, 2, 34, 10, 42],
    [48, 16, 56, 24, 50, 18, 58, 26],
    [12, 44, 4, 36, 14, 46, 6, 38],
    [60, 28, 52, 20, 62, 30, 54, 22],
    [3, 35, 11, 43, 1, 33, 9, 41],
    [51, 19, 59, 27, 49, 17, 57, 25],
    [15, 47, 7, 39, 13, 45, 5, 37],
    [63, 31, 55, 23, 61, 29, 53, 21],
], dtype=np.float32)


def dither(img: Image.Image, lo: int = 70, hi: int = 215) -> np.ndarray:
    """Ordnet dithering med "terskelbånd": alt mørkere enn `lo` blir svart,
    alt lysere enn `hi` hvitt, og flater imellom (grå felter) får et jevnt
    Bayer-mønster. Gir skarp tekst og rolige gråtoner på e-ink.
    Returnerer bool-array, True = svart."""
    g = np.asarray(img.convert("L"), dtype=np.float32)
    h, w = g.shape
    thr = np.tile(_BAYER8, (h // 8 + 1, w // 8 + 1))[:h, :w]
    thr = lo + (thr + 0.5) / 64.0 * (hi - lo)
    return g < thr


def to_png(black: np.ndarray) -> Image.Image:
    return Image.fromarray(np.where(black, 0, 255).astype(np.uint8), "L").convert("1")


def to_bin(black: np.ndarray) -> bytes:
    assert black.shape == (HEIGHT, WIDTH), black.shape
    data = np.packbits(black.astype(np.uint8), axis=1, bitorder="big").tobytes()
    assert len(data) == WIDTH * HEIGHT // 8
    return data


def encrypt(plain: bytes, key: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = hmac.new(key, plain, hashlib.sha256).digest()[:12]
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, plain, MAGIC)


def parse_key(text: str) -> bytes:
    key = bytes.fromhex(text.strip())
    if len(key) != 32:
        raise ValueError("IMAGE_KEY må være 64 hex-tegn (32 byte)")
    return key
