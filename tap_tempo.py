"""Captura de tap-tempo con ffplay y el teclado (sin dependencias fuera de la biblioteca estándar).

Uso (en TU terminal, no en la del editor de Claude):
    python3 tap_tempo.py              # sigue la lista tap_tempo_lista.csv donde la dejaste
    python3 tap_tempo.py --simular    # prueba el flujo con taps sintéticos, sin audio ni teclado
    python3 tap_tempo.py --prueba     # comprueba el cálculo del BPM

Por canción se reproducen DOS ventanas de 30 s (a ~25 % y ~65 % de la duración) y tú marcas el pulso
con la BARRA ESPACIADORA. Así se ve si el tempo cambia entre tramos. No se muestra el BPM calculado
por el sistema ni el de ninguna ventana, para no sesgar tu marcado.
Teclas: ESPACIO = marcar | r = repetir la ventana | d = marcar duda | s = saltar la canción | q = guardar y salir.
Salida: tap_tempo_resultados.csv (se guarda tras cada canción; se puede retomar).
Marca solo el pulso que marcarías con el pie. Si dudas entre mitad y doble, marca el que te sea natural y pulsa d.
"""
import csv
import json
import os
import random
import select
import statistics
import subprocess
import sys
import termios
import time
import tty

BASE = os.path.dirname(os.path.abspath(__file__))
LISTA = os.path.join(BASE, "tap_tempo_lista.csv")
SALIDA = os.environ.get("TAP_SALIDA") or os.path.join(BASE, "tap_tempo_resultados.csv")
MUSICA = os.path.join(BASE, "export", "music")
VENTANA_S = 30
POSICIONES = (0.25, 0.65)
DESCARTAR = 2          # primeras marcas, mientras la mano se acomoda
MIN_MARCAS = 8
CAMPOS = ["n", "id", "archivo", "pos1_s", "bpm_1", "cv_1", "marcas_1",
          "pos2_s", "bpm_2", "cv_2", "marcas_2", "dudas"]


def bpm_de_marcas(t):
    """BPM a partir de instantes de marca (s). Mediana de intervalos; cv = desviación/mediana.
    Descarta las primeras marcas y los intervalos de más de 2x la mediana (pausas)."""
    t = list(t)[DESCARTAR:]
    if len(t) < MIN_MARCAS:
        return None, None, len(t)
    iv = [b - a for a, b in zip(t, t[1:])]
    med = statistics.median(iv)
    iv = [x for x in iv if x <= 2 * med and x >= 0.4 * med]
    if len(iv) < MIN_MARCAS - 1:
        return None, None, len(t)
    med = statistics.median(iv)
    cv = statistics.pstdev(iv) / statistics.mean(iv)
    return round(60.0 / med, 1), round(cv, 3), len(t)


def duracion(ruta):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", ruta], capture_output=True, text=True)
    return float(r.stdout.strip())


def marcar_ventana(ruta, inicio, simular=False, bpm_sim=None):
    """Reproduce VENTANA_S s desde `inicio` y devuelve (marcas, accion)."""
    if simular:
        rng = random.Random(inicio)
        p = 60.0 / bpm_sim
        return [i * p + rng.gauss(0, 0.02) for i in range(int(VENTANA_S / p))], "ok"
    fd = sys.stdin.fileno()
    viejo = termios.tcgetattr(fd)
    marcas, accion = [], "ok"
    proc = subprocess.Popen(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet",
                             "-ss", str(inicio), "-t", str(VENTANA_S), ruta])
    t0 = time.monotonic()
    try:
        tty.setcbreak(fd)
        while proc.poll() is None:
            if select.select([sys.stdin], [], [], 0.05)[0]:
                c = sys.stdin.read(1)
                if c == " ":
                    marcas.append(time.monotonic() - t0)
                    print(f"\r  marcas: {len(marcas):3d}", end="", flush=True)
                elif c in ("r", "d", "s", "q"):
                    accion = c
                    if c in ("r", "s", "q"):
                        proc.terminate()
                        break
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, viejo)
        if proc.poll() is None:
            proc.terminate()
    print()
    return marcas, accion


def leer_hechas():
    if not os.path.exists(SALIDA):
        return {}
    with open(SALIDA, newline="", encoding="utf-8") as f:
        return {r["n"]: r for r in csv.DictReader(f)}


def guardar(hechas):
    with open(SALIDA, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        w.writeheader()
        for k in sorted(hechas, key=int):
            w.writerow(hechas[k])


def main():
    if "--prueba" in sys.argv:
        t = [i * 0.5 for i in range(20)]
        assert bpm_de_marcas(t)[0] == 120.0, bpm_de_marcas(t)
        t = [i * 0.5 + (0.01 if i % 2 else -0.01) for i in range(20)]
        b, cv, n = bpm_de_marcas(t)
        assert abs(b - 120.0) < 6.0 and cv < 0.1, (b, cv)
        assert bpm_de_marcas([0, 1, 2])[0] is None
        print("prueba del cálculo: ok")
        return
    simular = "--simular" in sys.argv
    lista = list(csv.DictReader(open(LISTA, encoding="utf-8")))
    hechas = leer_hechas()
    pendientes = [r for r in lista if r["n"] not in hechas]
    print(f"{len(hechas)} hechas, {len(pendientes)} pendientes")
    for r in pendientes:
        ruta = os.path.join(MUSICA, r["archivo"])
        if not simular and not os.path.exists(ruta):
            print("falta el archivo:", ruta)
            continue
        print(f"\n[{r['n']}/{len(lista)}] {r['titulo']}")
        dur = 240.0 if simular else duracion(ruta)
        fila = {"n": r["n"], "id": r["id"], "archivo": r["archivo"], "dudas": ""}
        salir = False
        for k, frac in enumerate(POSICIONES, 1):
            inicio = max(0, min(dur * frac, dur - VENTANA_S - 1))
            while True:
                if not simular:
                    print(f"  ventana {k}: marca el pulso con ESPACIO durante {VENTANA_S} s (empieza ya)")
                marcas, accion = marcar_ventana(ruta, inicio, simular, 100.0 + 7 * int(r["n"]) % 60)
                if accion == "r":
                    continue
                break
            if accion == "d":
                fila["dudas"] = "x"
            b, cv, n = bpm_de_marcas(marcas)
            fila.update({f"pos{k}_s": round(inicio), f"bpm_{k}": b if b else "", f"cv_{k}": cv if cv else "",
                         f"marcas_{k}": n})
            if accion in ("s", "q"):
                salir = accion == "q"
                break
        if fila.get("pos1_s") != "" and "pos1_s" in fila:
            hechas[r["n"]] = {c: fila.get(c, "") for c in CAMPOS}
            guardar(hechas)
        if salir:
            break
    print(f"\nGuardado en {SALIDA}")


if __name__ == "__main__":
    main()
