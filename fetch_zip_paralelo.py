"""Descarga completa y reanudable del ZIP FSL10K (Zenodo 3967852) con rangos HTTP en paralelo.

Escribe datasets/fsld/FSL10K.zip por bloques de 16 MiB; el archivo FSL10K.zip.estado guarda
los bloques terminados, de modo que se puede cortar y reanudar. Al final verifica el md5
publicado por Zenodo. Uso: .venv/bin/python -I -u fetch_zip_paralelo.py [hilos=16]
"""
import hashlib, json, os, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
URL = "https://zenodo.org/api/records/3967852/files/FSL10K.zip/content"
MD5 = "c260a1203a82c1dda80ec1de75e5e23f"
DEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasets", "fsld", "FSL10K.zip")
BLOQ = 16 << 20
hilos = int(sys.argv[1]) if len(sys.argv) > 1 else 16
tam = int(urllib.request.urlopen(urllib.request.Request(URL, method="HEAD")).headers["Content-Length"])
n = (tam + BLOQ - 1) // BLOQ
est_path = DEST + ".estado"
hechos = set(json.load(open(est_path))) if os.path.exists(est_path) else set()
if not os.path.exists(DEST):
    with open(DEST, "wb") as f: f.truncate(tam)
lock = threading.Lock(); t0 = time.time(); bytes0 = len(hechos) * BLOQ

def bloque(i):
    if i in hechos: return
    a, b = i * BLOQ, min((i + 1) * BLOQ, tam) - 1
    for intento in range(30):
        try:
            req = urllib.request.Request(URL, headers={"Range": f"bytes={a}-{b}"})
            with urllib.request.urlopen(req, timeout=120) as r: d = r.read()
            if len(d) != b - a + 1: raise IOError("bloque incompleto")
            break
        except Exception:
            time.sleep(min(60, 2 * intento + 1))
    else:
        raise RuntimeError(f"bloque {i} fallo")
    with lock:
        with open(DEST, "r+b") as f: f.seek(a); f.write(d)
        hechos.add(i); json.dump(sorted(hechos), open(est_path, "w"))
        k = len(hechos)
        if k % 10 == 0 or k == n:
            v = (k * BLOQ - bytes0) / max(time.time() - t0, 1) / 1e3
            print(f"{k}/{n} bloques ({100*k/n:.1f} %) {v:.0f} KB/s", flush=True)

with ThreadPoolExecutor(hilos) as ex: list(ex.map(bloque, range(n)))
h = hashlib.md5()
with open(DEST, "rb") as f:
    for c in iter(lambda: f.read(1 << 24), b""): h.update(c)
print("md5", h.hexdigest(), "OK" if h.hexdigest() == MD5 else "NO COINCIDE")
