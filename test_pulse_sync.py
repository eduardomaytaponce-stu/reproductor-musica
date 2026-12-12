from pulse_sync import PulseTempo


def _feed(sync, bpm, start=0):
    for t in range(start, start + 31):
        sync.add(t, bpm)


def test_paso_maximo():
    sync = PulseTempo(100, 130)
    _feed(sync, 70)
    _feed(sync, 110, 100)
    assert sync.update(130) == 135


def test_pulso_estable_no_cambia():
    sync = PulseTempo(100, 120)
    _feed(sync, 65)
    assert sync.update(30) == 120


def test_respeta_rango():
    sync = PulseTempo(100, 130, baseline=120)
    for i in range(10):
        _feed(sync, 60, i * 100)
        sync.update(i * 100 + 30)
    assert round(sync.target) == 117


def test_sin_datos_conserva():
    sync = PulseTempo(100, baseline=70)
    _feed(sync, 150)
    assert sync.update(100) == 100


def test_un_promedio_cada_30_s():
    sync = PulseTempo(100)
    out = [sync.add(t, 70 if t % 2 == 0 else 80) for t in range(61)]
    assert [a for a in out if a] == [75, 75]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
