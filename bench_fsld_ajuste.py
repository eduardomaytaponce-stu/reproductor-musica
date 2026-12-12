"""Prueba variantes de estimar_bpm SOLO con el grupo de ajuste (id par) del FSLD.
La evaluacion (id impar) no se toca aqui. Uso: .venv/bin/python -I bench_fsld_ajuste.py
"""
import json, os, sys
import numpy as np, librosa, scipy.stats
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyzer
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasets", "fsld")
SR = analyzer.SR_ANALYSIS; TOL = 0.04
meta = json.load(open(os.path.join(BASE, "muestra.json")))
datos = []
for sid, m in meta.items():
    if int(sid) % 2 != int(os.environ.get("PARIDAD", "0")): continue
    try: y, _ = librosa.load(os.path.join(BASE, "audio", m["archivo"]), sr=SR, mono=True)
    except Exception: continue
    if len(y) < SR * 2: continue
    if len(y) < SR * 30: y = np.tile(y, int(np.ceil(SR * 30 / len(y))))[: SR * 30]
    datos.append((librosa.onset.onset_strength(y=y, sr=SR), analyzer._fold_octava(m["bpm"])))
print("n ajuste:", len(datos))
def ev(fn):
    ok = 0
    for env, v in datos:
        e = analyzer._fold_octava(float(np.atleast_1d(fn(env))[0]))
        ok += abs(e - v) <= TOL * v
    return ok / len(datos)
print("base (start 120, std 1.0)", round(ev(lambda e: librosa.feature.tempo(onset_envelope=e, sr=SR)), 3))
for st in (90, 100, 110, 120, 130):
    for sd in (0.5, 1.0, 2.0):
        print(f"start={st} std={sd}", round(ev(lambda e: librosa.feature.tempo(onset_envelope=e, sr=SR, start_bpm=st, std_bpm=sd)), 3))
print("prior plano", round(ev(lambda e: librosa.feature.tempo(onset_envelope=e, sr=SR, prior=scipy.stats.uniform(30, 300))), 3))
print("hop 256", round(ev(lambda e: librosa.feature.tempo(onset_envelope=e, sr=SR)), 3))
