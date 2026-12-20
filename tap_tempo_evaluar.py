"""Compara el tap-tempo del usuario con el BPM del sistema (global y por tramo).

Lee tap_tempo_resultados.csv (tap_tempo.py) y tap_tempo_clave.csv (BPM calculado).
Verdad = BPM marcado; si las dos ventanas difieren <=8 %, se usa su promedio; si difieren más,
la canción se cuenta como 'tempo cambia' y cada ventana se compara con su tramo.
Métricas (como bench_fsld.py): Acc1 (+-4 %), Acc2 (con factores 2, 3, 1/2, 1/3), Plegado
(verdad plegada a 70-160). Se informa por grupo: 'tramo_difiere' y 'azar'.
Uso: python3 tap_tempo_evaluar.py [ruta_resultados.csv]
"""
import csv, os, sys
from collections import defaultdict
BASE = os.path.dirname(os.path.abspath(__file__))
RES = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("TAP_SALIDA") or os.path.join(BASE, "tap_tempo_resultados.csv")
TOL = 0.04

def fold(b):
    while b > 160: b /= 2
    while 0 < b < 70: b *= 2
    return b
def ok(e, v, fs): return any(abs(e - v * f) <= TOL * v * f for f in fs)
def num(x):
    try: return float(x)
    except (TypeError, ValueError): return None

clave = {r["n"]: r for r in csv.DictReader(open(os.path.join(BASE, "tap_tempo_clave.csv"), encoding="utf-8"))}
filas = []
for r in csv.DictReader(open(RES, encoding="utf-8")):
    k = clave.get(r["n"])
    b1, b2 = num(r["bpm_1"]), num(r["bpm_2"])
    if not k or not b1:
        continue
    verdad = (b1 + b2) / 2 if b2 and abs(b1 - b2) / b1 <= 0.08 else b1
    filas.append({"grupo": k["grupo"], "global": float(k["bpm_global"]), "verdad": verdad,
                  "cambia": bool(b2 and abs(b1 - b2) / b1 > 0.08), "duda": bool(r["dudas"])})
def resumen(t, rs):
    if not rs: return
    n = len(rs)
    a1 = sum(ok(r["global"], r["verdad"], [1]) for r in rs) / n
    a2 = sum(ok(r["global"], r["verdad"], [1, 2, 3, .5, 1 / 3]) for r in rs) / n
    pl = sum(ok(fold(r["global"]), fold(r["verdad"]), [1]) for r in rs) / n
    print(f"{t:<26} n={n:<3} Acc1={a1:.2f} Acc2={a2:.2f} Plegado={pl:.2f}")
print(f"canciones con marcado: {len(filas)}; el tempo cambia entre ventanas (>8 %): {sum(r['cambia'] for r in filas)}; con duda: {sum(r['duda'] for r in filas)}")
resumen("todas (BPM global)", filas)
for g in ("tramo_difiere", "azar"):
    resumen(g, [r for r in filas if r["grupo"] == g])
resumen("sin dudas", [r for r in filas if not r["duda"]])
resumen("el tempo no cambia", [r for r in filas if not r["cambia"]])
