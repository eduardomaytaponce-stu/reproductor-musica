"""Mide madmom (RNN+peine 2015 y TCN 2019) sobre la misma muestra FSLD que bench_fsld.py.

Se ejecuta con datasets/madmom_env/venv/bin/python (Python 3.10, numpy 1.23).
Mismo protocolo: bucles repetidos hasta 30 s, mono, evaluacion = id impar.
Metricas: Acc1 (+-4 %), Acc2, y Plegado (contra la verdad plegada a 70-160).
'est' = salida cruda del estimador; 'est_pleg' = salida plegada a 70-160,
que es lo que el proyecto devolveria. Las dos se comparan con la verdad plegada.
"""
import json
import os
import sys
import numpy as np
import soundfile as sf

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasets", "fsld")
TOL = 0.04
BPM_MIN, BPM_MAX = 70.0, 160.0


def fold(b):
    if not b or b <= 0:
        return 0.0
    while b > BPM_MAX:
        b /= 2.0
    while b < BPM_MIN:
        b *= 2.0
    return b


def ok(est, v, factores):
    return any(abs(est - v * f) <= TOL * v * f for f in factores)


def main():
    from madmom.features.beats import RNNBeatProcessor
    from madmom.features.tempo import TempoEstimationProcessor, TCNTempoHistogramProcessor
    from madmom.audio.signal import Signal
    meta = json.load(open(os.path.join(BASE, "muestra.json")))
    rnn = RNNBeatProcessor()
    tempo_rnn = TempoEstimationProcessor(fps=100, min_bpm=40, max_bpm=250)
    tcn = TCNTempoHistogramProcessor(min_bpm=40, max_bpm=250)
    filas = []
    for sid, m in meta.items():
        ruta = os.path.join(BASE, "audio", m["archivo"])
        try:
            y, sr = sf.read(ruta, dtype="float32", always_2d=True)
        except Exception:
            continue
        y = y.mean(axis=1)
        if len(y) < sr * 2:
            continue
        if len(y) < sr * 30:
            y = np.tile(y, int(np.ceil(sr * 30 / len(y))))[: sr * 30]
        sig = Signal(y, sample_rate=sr)
        v = m["bpm"]
        fila = {"id": int(sid), "verdad": v, "perc": m["percusion"], "dentro": BPM_MIN <= v <= BPM_MAX}
        try:
            t = tempo_rnn(rnn(sig))
            fila["rnn"] = float(t[0][0])
        except Exception as e:
            fila["rnn"] = 0.0
        try:
            h = tcn(sig)  # (tempi, fuerza)
            hist = np.asarray(h)
            fila["tcn"] = float(hist[np.argmax(hist[:, 1]), 0])
        except Exception as e:
            fila["tcn"] = 0.0
        filas.append(fila)
        if len(filas) % 50 == 0:
            print(len(filas), file=sys.stderr, flush=True)

    for nombre in ("rnn", "tcn"):
        print(f"=== madmom {nombre}")
        for etiqueta, sel in (("EVALUACION (id impar)", lambda r: r["id"] % 2 == 1),
                              ("AJUSTE (id par)", lambda r: r["id"] % 2 == 0)):
            rs = [r for r in filas if sel(r) and r[nombre] > 0]
            n = len(rs)
            if not n:
                continue
            a1 = sum(ok(r[nombre], r["verdad"], [1]) for r in rs) / n
            a2 = sum(ok(r[nombre], r["verdad"], [1, 2, 3, .5, 1 / 3]) for r in rs) / n
            pc = sum(ok(r[nombre], fold(r["verdad"]), [1]) for r in rs) / n
            pp = sum(ok(fold(r[nombre]), fold(r["verdad"]), [1]) for r in rs) / n
            print(f"{etiqueta:<24} n={n} Acc1={a1:.2f} Acc2={a2:.2f} Plegado(crudo)={pc:.2f} Plegado(est plegada)={pp:.2f}")
            for sub, f in (("con percusion", lambda r: r["perc"]), ("sin percusion", lambda r: not r["perc"]),
                           ("verdad en 70-160", lambda r: r["dentro"]), ("verdad fuera", lambda r: not r["dentro"])):
                q = [r for r in rs if f(r)]
                if q:
                    print(f"   {sub:<18} n={len(q):<4} Acc1={sum(ok(r[nombre], r['verdad'], [1]) for r in q)/len(q):.2f} "
                          f"Plegado(est plegada)={sum(ok(fold(r[nombre]), fold(r['verdad']), [1]) for r in q)/len(q):.2f}")
    with open(os.path.join(BASE, "resultados_fsld_madmom.json"), "w") as f:
        json.dump(filas, f)


if __name__ == "__main__":
    main()
