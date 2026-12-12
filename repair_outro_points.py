"""Recalcula solo los puntos de transición de las canciones que perdieron el cierre.

No toca BPM, secciones, intro ni cue points del usuario.
"""
import json
import os
import sqlite3

import numpy as np

from analyzer import DB_NAME, analyze_segment, find_optimal_transition_timestamps


def main():
    conn = sqlite3.connect(DB_NAME)
    rows = conn.execute(
        "SELECT id, filepath, duration, rms_full, sections, transition_points FROM songs"
    ).fetchall()
    fixed, missing = 0, []
    for song_id, path, duration, rms_json, sec_json, tp_json in rows:
        old = json.loads(tp_json or "[]")
        if not old or duration < 60 or old[-1]["timestamp_seg"] >= duration - 15.5:
            continue
        if not os.path.exists(path):
            missing.append(path)
            continue
        rms = json.loads(rms_json)
        sections = [(s["t_start"], s["t_end"]) for s in json.loads(sec_json)]
        times = find_optimal_transition_timestamps(duration, rms, sections)
        known = {p["timestamp_seg"]: p for p in old}
        max_rms = max(max(rms), 1e-6)
        points = []
        for i, ts in enumerate(times):
            data = known.get(ts) or analyze_segment(path, offset=ts, duration=min(15.0, duration - ts))
            if not data:
                continue
            energy = float(np.clip(round(float(np.mean(data["rms"] or [0])) / max_rms, 3), 0, 1))
            kind = "intro" if i == 0 else "outro" if i == len(times) - 1 else f"segmento_{i + 1}"
            points.append({**data, "timestamp_seg": ts, "tipo": kind, "energia": energy,
                           "clase": f"nivel_{max(1, min(10, int(np.ceil(energy * 10))))}"})
        outro = points[-1]
        conn.execute(
            "UPDATE songs SET transition_points=?, outro_rms=?, outro_chroma=?, "
            "outro_spectral_centroid=?, outro_beats=? WHERE id=?",
            (json.dumps(points), *(json.dumps(outro[k]) for k in ("rms", "chroma", "spectral_centroid", "beats")), song_id),
        )
        conn.commit()
        fixed += 1
    left = sum(
        1 for d, tp in conn.execute("SELECT duration, transition_points FROM songs")
        if d >= 60 and json.loads(tp or "[]") and json.loads(tp)[-1]["timestamp_seg"] < d - 15.5
    )
    print(f"corregidas {fixed} | sin archivo {len(missing)} | aún sin cierre {left}")


if __name__ == "__main__":
    main()
