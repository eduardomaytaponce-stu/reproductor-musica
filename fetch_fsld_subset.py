"""Descarga una muestra del Freesound Loop Dataset (Zenodo 3967852) sin bajar los 8,8 GB.

Lee el directorio central del ZIP remoto por rangos HTTP y trae solo los archivos de audio
elegidos (bucles con tempo anotado y no descartados). Destino: datasets/fsld/audio/.
Uso: .venv/bin/python fetch_fsld_subset.py [N=600]
Las licencias de cada sonido son Creative Commons por sonido (ver su metadatos en el ZIP);
el audio se usa solo para medir y no se redistribuye.
"""
import glob
import io
import json
import os
import random
import re
import struct
import sys
import threading
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor

URL = "https://zenodo.org/api/records/3967852/files/FSL10K.zip/content"
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasets", "fsld")
OUT = os.path.join(BASE, "audio")
SEED = 2026


def rango(a, b):
    req = urllib.request.Request(URL, headers={"Range": f"bytes={a}-{b}"})
    for intento in range(6):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception:
            if intento == 5:
                raise
    return b""


class ZipRemoto(io.RawIOBase):
    """Archivo de solo lectura sobre HTTP con caché de bloques."""

    def __init__(self, tam, bloque=1 << 20):
        self.tam, self.pos, self.bloque, self.cache = tam, 0, bloque, {}
        self.lock = threading.Lock()

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.tam + off
        return self.pos

    def _bloque(self, i):
        with self.lock:
            if i in self.cache:
                return self.cache[i]
        a = i * self.bloque
        d = rango(a, min(a + self.bloque, self.tam) - 1)
        with self.lock:
            self.cache[i] = d
        return d

    def read(self, n=-1):
        if n < 0:
            n = self.tam - self.pos
        n = min(n, self.tam - self.pos)
        out = bytearray()
        while n > 0:
            i, o = divmod(self.pos, self.bloque)
            d = self._bloque(i)[o:o + n]
            if not d:
                break
            out += d
            self.pos += len(d)
            n -= len(d)
        return bytes(out)


def usables():
    ids = {}
    for f in glob.glob(os.path.join(BASE, "ann", "annotations", "*", "sound-*.json")):
        d = json.load(open(f))
        if d.get("discard") or not d.get("defined_tempo"):
            continue
        try:
            bpm = float(d["bpm"])
        except Exception:
            continue
        ids[int(re.search(r"sound-(\d+)", f).group(1))] = (bpm, d)
    return ids


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    os.makedirs(OUT, exist_ok=True)
    tam = int(urllib.request.urlopen(urllib.request.Request(URL, method="HEAD")).headers["Content-Length"])
    zf = zipfile.ZipFile(ZipRemoto(tam, bloque=1 << 20))
    nombres = [i for i in zf.infolist() if not i.is_dir()]
    audio = {}
    for i in nombres:
        m = re.search(r"(?:^|/)(\d+)(?:[_-][^/]*)?\.(wav|ogg|mp3|flac)$", i.filename)
        if m:
            audio[int(m.group(1))] = i
    ann = usables()
    comunes = sorted(set(audio) & set(ann))
    print(f"audio en el ZIP: {len(audio)}; anotaciones usables: {len(ann)}; comunes: {len(comunes)}")
    if not comunes:
        print("ejemplos de nombres:", [i.filename for i in nombres[:8]])
        return
    random.Random(SEED).shuffle(comunes)
    elegidos = comunes[:n]
    meta = {}

    def traer(sid):
        info = audio[sid]
        dest = os.path.join(OUT, f"{sid}{os.path.splitext(info.filename)[1]}")
        if not os.path.exists(dest) or os.path.getsize(dest) != info.file_size:
            off = info.header_offset
            # cabecera local (30 bytes + nombre + extra) y datos, en una sola petición
            blob = rango(off, off + 30 + len(info.filename.encode()) + 512 + info.compress_size)
            nlen, elen = struct.unpack("<HH", blob[26:30])
            datos = blob[30 + nlen + elen: 30 + nlen + elen + info.compress_size]
            if info.compress_type == zipfile.ZIP_STORED:
                crudo = datos
            elif info.compress_type == zipfile.ZIP_DEFLATED:
                crudo = zlib.decompress(datos, -15)
            else:
                raise RuntimeError(f"compresion no soportada: {info.compress_type}")
            if len(crudo) != info.file_size or zlib.crc32(crudo) != info.CRC:
                raise RuntimeError(f"archivo corrupto: {info.filename}")
            with open(dest + ".part", "wb") as o:
                o.write(crudo)
            os.replace(dest + ".part", dest)
        meta[sid] = {"archivo": os.path.basename(dest), "bpm": ann[sid][0],
                     "percusion": ann[sid][1].get("instrumentation", {}).get("percussion"),
                     "firma": ann[sid][1].get("signature")}
        return sid

    hechos = 0
    with ThreadPoolExecutor(16) as ex:
        for _ in ex.map(traer, elegidos):
            hechos += 1
            if hechos % 25 == 0:
                print(f"{hechos}/{len(elegidos)}", flush=True)
    json.dump(meta, open(os.path.join(BASE, "muestra.json"), "w"), indent=1)
    print("listo:", len(meta))


if __name__ == "__main__":
    main()
