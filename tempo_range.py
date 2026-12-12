"""
Rango de tempo de una playlist con BPM objetivo (misma regla que TempoRange.kt).

Una canción puede entrar en la mezcla si el tempo medio de la parte que seguro
va a sonar (los cue points del usuario o, si no hay, el coro) está a ±8 % del
objetivo. No se aceptan equivalencias de mitad o doble.
"""

TOLERANCE = 0.08          # decisión de diseño: el mismo límite del ajuste de velocidad
CHORUS_MAX_SEC = 30.0     # igual que la protección del coro en el reproductor
DEFAULT_MARGIN_SEC = 8.0


def _fold_to(value, reference):
    """Corrige errores de octava de una sección respecto del tempo global."""
    return min((value * k for k in (0.5, 1.0, 2.0)), key=lambda v: abs(v - reference))


def tempo_sections(bpm, sections):
    """Secciones con su tempo ya corregido; se exportan al teléfono."""
    if not bpm or bpm <= 0:
        return []
    return [{
        "t_start": s["t_start"],
        "t_end": s["t_end"],
        "bpm": round(_fold_to(s["bpm_local"], bpm), 2) if s.get("bpm_local", 0) > 0 else 0.0,
        "arousal": s.get("arousal", 0.0),
    } for s in (sections or [])]


def playing_regions(sections, user_cues, duration):
    """Tramos que seguro suenan: los cue points; si no hay, el coro principal."""
    cues = []
    for c in user_cues or []:
        if isinstance(c.get("t"), (int, float)):
            margin = c.get("marginSec") or DEFAULT_MARGIN_SEC
            cues.append((max(0.0, c["t"] - margin), c["t"] + margin))
    if cues:
        return cues
    intro_limit = min(20.0, (duration or 0) * 0.10)
    body = [s for s in (sections or []) if s["t_start"] >= intro_limit]
    chorus = max(body, key=lambda s: s.get("arousal", 0.0), default=None)
    if not chorus or chorus.get("arousal", 0.0) <= 0:
        return []
    return [(chorus["t_start"], min(chorus["t_end"], chorus["t_start"] + CHORUS_MAX_SEC))]


def part_bpm(bpm, sections, user_cues=None, duration=0.0):
    """Tempo medio de la parte que suena, ponderado por segundos; si no hay datos, el global."""
    if not bpm or bpm <= 0:
        return 0.0
    folded = tempo_sections(bpm, sections)
    total = weight = 0.0
    for start, end in playing_regions(folded, user_cues, duration):
        for s in folded:
            overlap = min(end, s["t_end"]) - max(start, s["t_start"])
            if overlap > 0 and s["bpm"] > 0:
                total += s["bpm"] * overlap
                weight += overlap
    return round(total / weight, 2) if weight else float(bpm)


def in_range(value, target):
    return value > 0 and abs(value - target) <= TOLERANCE * target + 1e-9


def restrict_pool(pool, current_id, target, bpm_of):
    """
    Deja solo las canciones en rango. Si ninguna otra lo está, devuelve la más
    cercana al objetivo para que la música no se corte.
    """
    if not target or target <= 0:
        return pool
    others = [s for s in pool if s["id"] != current_id]
    fitting = [s for s in others if in_range(bpm_of(s), target)]
    if fitting:
        return fitting
    with_tempo = [s for s in others if bpm_of(s) > 0]
    if not with_tempo:
        return pool
    return [min(with_tempo, key=lambda s: abs(bpm_of(s) - target))]
