"""Regla de adaptación del tempo a la frecuencia cardiaca (misma que PulseTempo.kt).

Uso:  python pulse_sync.py   -> simula una sesión de entrenamiento.
"""

SAMPLE_S, BLOCK_S, STALE_S, MAX_STEP, DEAD_BAND = 5, 30, 60, 5.0, 3.0


def _clip(x, low, high):
    return max(low, min(high, x))


class PulseTempo:
    def __init__(self, start_bpm, playlist_bpm=None, baseline=None):
        goal = _clip(playlist_bpm, 70.0, 160.0) if playlist_bpm else None
        self.low, self.high = (max(70.0, 0.9 * goal), min(160.0, 1.1 * goal)) if goal else (70.0, 160.0)
        self._start = self.target = _clip(goal or start_bpm, self.low, self.high)
        self.baseline = baseline  # promedio del primer bloque de la sesión
        self._block = []  # lecturas del bloque en curso
        self._block_start = 0
        self._last = None  # (segundos, promedio)
        self._sample = None  # instante de la última lectura tomada

    def add(self, now, bpm):
        """Devuelve el promedio solo cuando se completa un bloque de 30 s."""
        if not 30 <= bpm <= 220:
            return None
        if self._sample is not None and now - self._sample < SAMPLE_S:
            return None  # una lectura cada 5 s
        self._sample = now
        average = None
        if self._block and now - self._block_start > 2 * BLOCK_S:
            self._block = []  # bloque con un corte largo
        if self._block and now - self._block_start >= BLOCK_S:
            average = sum(self._block) / len(self._block)
            self._last = (now, average)
            if self.baseline is None:
                self.baseline = average
            self._block = []
        if not self._block:
            self._block_start = now
        self._block.append(bpm)
        return average

    def update(self, now):
        """Una vez por canción. Sin datos recientes se conserva el objetivo."""
        if self.baseline is None or self._last is None or now - self._last[0] > STALE_S:
            return self.target
        pulse = self._last[1]
        delta = _clip(self._start + pulse - self.baseline, self.low, self.high) - self.target
        if abs(delta) >= DEAD_BAND:
            self.target += _clip(delta, -MAX_STEP, MAX_STEP)
        return self.target


if __name__ == "__main__":
    sync = PulseTempo(start_bpm=120, playlist_bpm=130)
    # calentamiento, esfuerzo y vuelta a la calma: un pulso por canción de 3 minutos
    for song, pulse in enumerate([90, 115, 140, 160, 165, 150, 110, 95], 1):
        end = song * 180
        for t in range(end - BLOCK_S, end + 1):
            sync.add(t, pulse)
        print(f"canción {song}: pulso {pulse:3d} lpm -> tempo objetivo {sync.update(end):.0f} BPM")
