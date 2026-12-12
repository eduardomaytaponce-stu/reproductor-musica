"""Mide `estimar_bpm` (analyzer.py) sobre la muestra del Freesound Loop Dataset.

Requiere datasets/fsld/muestra.json y datasets/fsld/audio/ (ver fetch_fsld_subset.py).
Separa los datos en 'ajuste' (id par) y 'evaluacion' (id impar): cualquier cambio de
umbrales se decide con 'ajuste' y la cifra que se reporta sale de 'evaluacion'.
Métricas: Acc1 (±4 %), Acc2 (Acc1 con factores 2, 3, 1/2, 1/3) y Plegado
(Acc1 contra la verdad plegada a [70, 160], que es lo que el proyecto puede devolver).
Los bucles son cortos y de tempo fijo; el resultado no se traslada tal cual a canciones.
"""
import json
import os
import sys
from collections import defaultdict

import librosa
import numpy as np

import analyzer

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasets", "fsld")
TOL = 0.04
SR = analyzer.SR_ANALYSIS


def acierta(est, verdad, factores):
    return any(abs(est - verdad * f) <= TOL * verdad * f for f in factores)


def main():
    meta = json.load(open(os.path.join(BASE, "muestra.json")))
    filas = []
    for sid, m in meta.items():
        ruta = os.path.join(BASE, "audio", m["archivo"])
        try:
            y, _ = librosa.load(ruta, sr=SR, mono=True)
        except Exception:
            continue
        if len(y) < SR * 2:
            continue
        # los bucles son cortos: se repiten hasta 30 s, como si sonaran en bucle
        if len(y) < SR * 30:
            y = np.tile(y, int(np.ceil(SR * 30 / len(y))))[: SR * 30]
        est, _ = analyzer.estimar_bpm(y, SR)
        v = m["bpm"]
        pleg = analyzer._fold_octava(v)
        filas.append({"id": int(sid), "verdad": v, "est": est, "perc": m["percusion"],
                      "a1": acierta(est, v, [1]),
                      "a2": acierta(est, v, [1, 2, 3, 0.5, 1 / 3]),
                      "ap": acierta(est, pleg, [1]),
                      "dentro": 70 <= v <= 160})

    def resumen(titulo, rs):
        if not rs:
            return
        n = len(rs)
        print(f"{titulo:<34} n={n:<4} Acc1={sum(r['a1'] for r in rs)/n:.2f} "
              f"Acc2={sum(r['a2'] for r in rs)/n:.2f} Plegado={sum(r['ap'] for r in rs)/n:.2f}")

    ev = [r for r in filas if r["id"] % 2 == 1]
    aj = [r for r in filas if r["id"] % 2 == 0]
    print(f"bucles medidos: {len(filas)} (ajuste {len(aj)}, evaluacion {len(ev)})")
    for nombre, rs in (("AJUSTE", aj), ("EVALUACION", ev)):
        print(f"--- {nombre}")
        resumen("todos", rs)
        resumen("tempo verdadero en 70-160", [r for r in rs if r["dentro"]])
        resumen("tempo verdadero fuera de 70-160", [r for r in rs if not r["dentro"]])
        resumen("con percusion", [r for r in rs if r["perc"]])
        resumen("sin percusion", [r for r in rs if not r["perc"]])
    # errores de octava en evaluacion
    cat = defaultdict(int)
    for r in ev:
        if r["a1"]:
            cat["exacto"] += 1
        else:
            q = r["est"] / r["verdad"]
            for nom, f in (("x2", 2), ("x1/2", 0.5), ("x3", 3), ("x1/3", 1 / 3), ("x3/2", 1.5), ("x2/3", 2 / 3)):
                if abs(q - f) <= TOL * f:
                    cat[nom] += 1
                    break
            else:
                cat["otro"] += 1
    print("relacion estimado/verdad (evaluacion):", dict(cat))
    with open(os.path.join(BASE, "resultados_fsld.json"), "w") as f:
        json.dump(filas, f)


if __name__ == "__main__":
    main()
