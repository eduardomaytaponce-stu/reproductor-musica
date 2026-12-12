"""
Tests de las funciones puras (sin audio ni DAC). Ejecutar:
    python test_basics.py        (o:  uv run python test_basics.py)

Cubre lo crítico que no debe regresar: corrección de octava del BPM, clasificación
de mood, y el motor de decisión de transiciones.
"""

import sys


def _check(nombre, cond):
    estado = "✔" if cond else "✘ FALLA"
    print(f"  {estado}  {nombre}")
    return bool(cond)


def test_fold_octava():
    from analyzer import _fold_octava
    casos = [
        ("199 -> ~99 (×2)", abs(_fold_octava(199) - 99.5) < 0.6),
        ("258 -> ~129", abs(_fold_octava(258) - 129) < 1.0),
        ("161 -> ~80.5", abs(_fold_octava(161) - 80.5) < 0.6),
        ("57 -> 114 (½)", abs(_fold_octava(57) - 114) < 0.6),
        ("99 se mantiene", abs(_fold_octava(99) - 99) < 0.01),
        ("144 se mantiene", abs(_fold_octava(144) - 144) < 0.01),
        ("0 -> 0", _fold_octava(0) == 0),
    ]
    return all(_check(n, c) for n, c in casos)


def test_mood():
    from export_library import mood_por_bpm
    casos = [
        ("143 -> accion", mood_por_bpm(143) == "accion"),
        ("120 -> energia", mood_por_bpm(120) == "energia"),
        ("100 -> enfoque", mood_por_bpm(100) == "enfoque"),
        ("80 -> relax", mood_por_bpm(80) == "relax"),
    ]
    return all(_check(n, c) for n, c in casos)


def test_split_title():
    from export_library import split_title
    t, a = split_title("Adele - Skyfall.flac")
    casos = [
        ("autor/título separados", t == "Skyfall" and a == "Adele"),
        ("sin guion -> sin autor", split_title("Intro.flac") == ("Intro", "")),
    ]
    return all(_check(n, c) for n, c in casos)


def test_transicion():
    import numpy as np
    from transition import calcular_transicion_optima

    def seg(idx, n=30):
        ch = np.zeros((n, 12)); ch[:, idx] = 1.0
        beats = [i * 0.5 for i in range(1, n)]
        return {"rms": [0.3] * n, "chroma": ch.tolist(),
                "spectral_centroid": [2000.0] * n, "beats": beats}

    r1 = calcular_transicion_optima(seg([0, 4, 7]), seg([0, 4, 7]), 120, 122)
    r4 = calcular_transicion_optima(seg([0, 4, 7]), seg([1, 6, 11]), 90, 150)
    casos = [
        ("estructura JSON válida", "tipo_transicion" in r1 and "parametros" in r1),
        ("BPM cercano + misma armonía -> crossfade_suave",
         r1["tipo_transicion"] == "crossfade_suave"),
        ("tipo es uno de los 4 válidos",
         r4["tipo_transicion"] in ("crossfade_suave", "barrido_filtro", "eco_delay", "freno_vinilo")),
        ("duración positiva", r1["parametros"]["duracion_seg"] > 0),
        ("parámetros incluyen handover espectral LR4",
         r1["parametros"].get("handover_espectral") is True
         and r1["parametros"].get("orden_filtro") == "LR4_24dB_oct"
         and 100.0 <= r1["parametros"].get("fc_corte_hz", 0) <= 200.0),
    ]
    return all(_check(n, c) for n, c in casos)


def test_handover_espectral_lr4():
    import numpy as np
    from transition import calcular_fc_adaptativa, aplicar_handover_espectral_lr4

    fc_oscura = calcular_fc_adaptativa([800.0, 900.0])
    fc_brillante = calcular_fc_adaptativa([3200.0, 3500.0])
    fc_vacia = calcular_fc_adaptativa([])

    # Señal de prueba estéreo: A tiene sub-bajo 60 Hz, B tiene agudo 3000 Hz (y viceversa)
    sr = 96000  # prueba también Hi-Res 96 kHz para validar estabilidad float64 SOS
    n = int(sr * 2.0)
    t = np.arange(n) / sr
    sub_60 = 0.6 * np.sin(2 * np.pi * 60.0 * t)
    high_3k = 0.4 * np.sin(2 * np.pi * 3000.0 * t)

    tail = np.column_stack([sub_60, sub_60]).astype(np.float32)       # A solo sub-bajo
    head = np.column_stack([high_3k, high_3k]).astype(np.float32)     # B solo agudo
    mix = aplicar_handover_espectral_lr4(tail, head, sr=sr, fc_hz=130.0)

    # En los últimos 15% del cruce, el sub-bajo de A debe haber salido (RMS bajo)
    rms_sub_inicio = float(np.sqrt(np.mean(mix[: int(0.15 * n)] ** 2)))
    rms_sub_final = float(np.sqrt(np.mean(mix[int(0.85 * n) :] ** 2)))

    # Dos sub-bajos distintos (60 Hz vs 82 Hz): el handover debe conservar la potencia RMS (~0.424)
    sub_82 = 0.6 * np.sin(2 * np.pi * 82.0 * np.arange(n) / 44100)
    tail_44 = np.column_stack([0.6 * np.sin(2 * np.pi * 60.0 * np.arange(n) / 44100)] * 2).astype(np.float32)
    head_82 = np.column_stack([sub_82, sub_82]).astype(np.float32)
    mix_doble_sub = aplicar_handover_espectral_lr4(tail_44, head_82, sr=44100, fc_hz=130.0)
    rms_doble_sub = float(np.sqrt(np.mean(mix_doble_sub ** 2)))

    casos = [
        ("fc adaptativa oscura > brillante", fc_oscura > fc_brillante),
        ("fc por defecto sin centroides == 130 Hz", fc_vacia == 130.0),
        ("salida LR4 96kHz sin NaN/Inf", bool(np.all(np.isfinite(mix))) and len(mix) == n),
        ("Bass Swap atenúa sub-bajo saliente al final", rms_sub_final < rms_sub_inicio),
        ("Bass Swap conserva potencia RMS (0.40 <= RMS <= 0.45)", 0.40 <= rms_doble_sub <= 0.45),
    ]
    return all(_check(n_msg, c) for n_msg, c in casos)


def main():
    suites = [
        ("Corrección de octava del BPM", test_fold_octava),
        ("Clasificación de mood", test_mood),
        ("Parseo autor/título", test_split_title),
        ("Motor de transiciones", test_transicion),
        ("Handover espectral LR4 (Bass Swap)", test_handover_espectral_lr4),
    ]
    ok = True
    for nombre, fn in suites:
        print(f"\n== {nombre} ==")
        try:
            ok = fn() and ok
        except Exception as e:
            print(f"  ✘ EXCEPCIÓN: {e}")
            ok = False
    print("\n" + ("✅ TODOS LOS TESTS PASARON" if ok else "❌ HAY TESTS FALLANDO"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
