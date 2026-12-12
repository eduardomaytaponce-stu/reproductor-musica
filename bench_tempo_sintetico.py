"""Banco sintético de tempo: mide `estimar_bpm` (analyzer.py) con audio de tempo conocido.

Sin descargas. Verdad exacta por construcción. Métricas estándar:
  Acc1: acierto con tolerancia del 4 % del tempo verdadero.
  Acc2: Acc1 aceptando además factores 2, 3, 1/2 y 1/3.
  Acc_plegado: Acc1 contra la verdad plegada al rango [70, 160] que usa el proyecto.
Uso: .venv/bin/python bench_tempo_sintetico.py [--rapido]
"""
import sys
import numpy as np
import analyzer

SR = analyzer.SR_ANALYSIS
DUR = 45.0
TOL = 0.04
RNG = np.random.default_rng(2026)


def _env(n, tau):
    return np.exp(-np.arange(n) / (tau * SR))


def _golpe(kind, n):
    t = np.arange(n) / SR
    if kind == "click":
        return np.sin(2 * np.pi * 1500 * t) * _env(n, 0.004)
    if kind == "bombo":
        f = 120 * np.exp(-t * 18) + 45
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.12)
    if kind == "caja":
        return RNG.standard_normal(n) * _env(n, 0.07)
    if kind == "suave":  # ataque lento, percusión débil
        return np.sin(2 * np.pi * 220 * t) * np.minimum(t / 0.08, 1) * _env(n, 0.25)
    raise ValueError(kind)


def _poner(y, pos, g, amp):
    i = int(pos * SR)
    if i >= len(y):
        return
    m = min(len(g), len(y) - i)
    y[i:i + m] += amp * g[:m]


def patron(bpm, tipo, dur=DUR, swing=0.0):
    """Genera audio con tempo `bpm` (negras por minuto)."""
    y = np.zeros(int(dur * SR))
    beat = 60.0 / bpm
    n = int(0.4 * SR)
    k = 0
    while k * beat < dur:
        t0 = k * beat
        if tipo == "clicks":
            _poner(y, t0, _golpe("click", n), 1.0)
        elif tipo == "bombo_caja":
            _poner(y, t0, _golpe("bombo", n), 1.0)
            if k % 2 == 1:
                _poner(y, t0, _golpe("caja", n), 0.7)
            off = t0 + beat / 2 * (1 + swing)
            _poner(y, off, _golpe("caja", n), 0.25)
        elif tipo == "debil":
            _poner(y, t0, _golpe("suave", n), 0.6)
        k += 1
    if tipo in ("bombo_caja", "debil"):  # colchón armónico que compite con la percusión
        t = np.arange(len(y)) / SR
        y += 0.15 * sum(np.sin(2 * np.pi * f * t) for f in (261.6, 329.6, 392.0))
    y += 0.02 * RNG.standard_normal(len(y))
    return y.astype(np.float32)


def rampa(b0, b1, dur=DUR):
    """Tempo que cambia linealmente de b0 a b1 (verdad = promedio)."""
    y = np.zeros(int(dur * SR))
    t, n = 0.0, int(0.4 * SR)
    while t < dur:
        _poner(y, t, _golpe("bombo", n), 1.0)
        b = b0 + (b1 - b0) * t / dur
        t += 60.0 / b
    y += 0.02 * RNG.standard_normal(len(y))
    return y.astype(np.float32), (b0 + b1) / 2


def acierta(est, verdad, factores):
    return any(abs(est - verdad * f) <= TOL * verdad * f for f in factores)


def main():
    rapido = "--rapido" in sys.argv
    tempos = list(range(60, 201, 10 if not rapido else 20))
    tipos = ["clicks", "bombo_caja", "debil"]
    filas = []
    for tipo in tipos:
        for bpm in tempos:
            y = patron(bpm, tipo)
            est, _ = analyzer.estimar_bpm(y, SR)
            plegada = analyzer._fold_octava(bpm)
            filas.append((tipo, bpm, est,
                          acierta(est, bpm, [1]),
                          acierta(est, bpm, [1, 2, 3, 0.5, 1 / 3]),
                          acierta(est, plegada, [1])))
    # variantes difíciles
    for sw in (0.15, 0.3):
        for bpm in (90, 120, 140):
            y = patron(bpm, "bombo_caja", swing=sw)
            est, _ = analyzer.estimar_bpm(y, SR)
            filas.append((f"swing{int(sw * 100)}", bpm, est, acierta(est, bpm, [1]),
                          acierta(est, bpm, [1, 2, 3, 0.5, 1 / 3]),
                          acierta(est, analyzer._fold_octava(bpm), [1])))
    for b0, b1 in ((100, 120), (90, 130)):
        y, v = rampa(b0, b1)
        est, _ = analyzer.estimar_bpm(y, SR)
        filas.append((f"rampa{b0}-{b1}", v, est, acierta(est, v, [1]),
                      acierta(est, v, [1, 2, 3, 0.5, 1 / 3]),
                      acierta(est, analyzer._fold_octava(v), [1])))

    print(f"{'tipo':<14}{'verdad':>8}{'estimado':>10}  Acc1 Acc2 Plegado")
    for t, v, e, a1, a2, ap in filas:
        print(f"{t:<14}{v:>8.1f}{e:>10.2f}  {'si' if a1 else '--':>4} {'si' if a2 else '--':>4} {'si' if ap else '--':>6}")
    print()
    for grupo, sel in (("todo", lambda r: True),
                       ("dentro 70-160", lambda r: 70 <= r[1] <= 160),
                       ("fuera 70-160", lambda r: not 70 <= r[1] <= 160)):
        rs = [r for r in filas if sel(r)]
        if rs:
            n = len(rs)
            print(f"{grupo:<14} n={n:<3} Acc1={sum(r[3] for r in rs)/n:.2f} "
                  f"Acc2={sum(r[4] for r in rs)/n:.2f} Plegado={sum(r[5] for r in rs)/n:.2f}")
    for tipo in tipos:
        rs = [r for r in filas if r[0] == tipo and 70 <= r[1] <= 160]
        n = len(rs)
        print(f"  {tipo:<12} (70-160) n={n} Acc1={sum(r[3] for r in rs)/n:.2f} "
              f"Plegado={sum(r[5] for r in rs)/n:.2f}")


if __name__ == "__main__":
    main()
