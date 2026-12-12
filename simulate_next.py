"""Simulación de la regla de siguiente pista (la de /api/songs/smart_next).

300 sesiones de 20 pistas, semilla fija. Uso: python simulate_next.py
"""
import json
import os
import random
import sqlite3

import numpy as np

from analyzer import DB_NAME
from transition import _compatibilidad_tonal_chroma, _diff_bpm_relativa_octava, _perfil_chroma

SESSIONS, LENGTH, SEED = 300, 20, 2026


def load():
    songs = {}
    query = "SELECT filepath, bpm, outro_chroma, intro_chroma FROM songs ORDER BY id"
    for path, bpm, outro, intro in sqlite3.connect(DB_NAME).execute(query):
        name = os.path.basename(path)  # la base tiene filas repetidas
        if bpm > 0 and name not in songs and os.path.exists(path):
            songs[name] = (bpm, _perfil_chroma({"chroma": json.loads(outro or "[]")}),
                           _perfil_chroma({"chroma": json.loads(intro or "[]")}))
    return list(songs.values())


def simulate(songs, w_tempo, w_chroma, shuffle=False):
    rng = random.Random(SEED)
    n = len(songs)
    tempo = np.array([[_diff_bpm_relativa_octava(a[0], b[0])[0] for b in songs] for a in songs])
    harm = np.array([[_compatibilidad_tonal_chroma(a[1], b[2])[0] for b in songs] for a in songs])
    score = w_tempo * np.maximum(0, 1 - tempo / 0.5) + w_chroma * harm
    limit = int(round(n * 0.27))
    used, diffs, affinity = set(), [], []
    for _ in range(SESSIONS):
        history = [rng.randrange(n)]
        for _ in range(LENGTH - 1):
            current = history[-1]
            recent = set(history[-limit:])
            candidates = [i for i in range(n) if i not in recent]
            nxt = rng.choice(candidates) if shuffle else max(candidates, key=lambda i: score[current, i])
            diffs.append(tempo[current, nxt])
            affinity.append(harm[current, nxt])
            history.append(nxt)
        used.update(history)
    return 100 * np.mean(diffs), np.mean(affinity), 100 * len(used) / n


if __name__ == "__main__":
    songs = load()
    print(f"canciones: {len(songs)}")
    for label, args in [("azar", (0, 0, True)), ("solo tempo", (1.0, 0.0)), ("tempo+croma 60/40", (0.6, 0.4))]:
        diff, harm, used = simulate(songs, *args)
        print(f"{label:18s} dif. tempo {diff:5.2f} % | afinidad {harm:.3f} | biblioteca usada {used:.0f} %")
