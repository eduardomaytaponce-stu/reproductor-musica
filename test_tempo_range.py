"""Pruebas de la regla de rango de tempo. Uso: python test_tempo_range.py"""

from tempo_range import in_range, part_bpm, restrict_pool

SECTIONS = [
    {"t_start": 0, "t_end": 30, "bpm_local": 100, "arousal": 0.2},
    {"t_start": 30, "t_end": 60, "bpm_local": 128, "arousal": 0.9},
    {"t_start": 60, "t_end": 120, "bpm_local": 100, "arousal": 0.4},
]


def test_part_bpm():
    # Sin cue points manda el coro (sección de mayor intensidad).
    assert part_bpm(100, SECTIONS, [], 120) == 128
    # Con cue point manda su ventana, no el coro.
    assert part_bpm(100, SECTIONS, [{"t": 90, "marginSec": 8}], 120) == 100
    # Ventana a caballo entre dos secciones: media ponderada por segundos.
    assert part_bpm(100, SECTIONS, [{"t": 60, "marginSec": 10}], 120) == 114
    # Una sección medida al doble se corrige antes de promediar.
    assert part_bpm(100, [dict(SECTIONS[1], bpm_local=200)], [], 300) == 100
    assert part_bpm(100, [], [], 120) == 100
    assert part_bpm(0, SECTIONS, [], 120) == 0


def test_in_range():
    assert in_range(128, 128) and in_range(138.2, 128) and in_range(117.8, 128)
    assert not in_range(117, 128) and not in_range(139, 128)
    assert not in_range(64, 128), "la mitad del tempo no cuenta"
    assert not in_range(0, 128)


def test_restrict_pool():
    songs = [{"id": i, "bpm": b} for i, b in enumerate((90, 125, 130, 150, 0))]
    bpm = lambda s: s["bpm"]
    assert [s["id"] for s in restrict_pool(songs, 0, 128, bpm)] == [1, 2]
    assert [s["id"] for s in restrict_pool(songs, 1, 128, bpm)] == [2]
    assert [s["id"] for s in restrict_pool(songs, 0, 200, bpm)] == [3], "ninguna en rango: la más cercana"
    assert restrict_pool(songs, 0, None, bpm) == songs


if __name__ == "__main__":
    for test in (test_part_bpm, test_in_range, test_restrict_pool):
        test()
        print("✔", test.__name__)
