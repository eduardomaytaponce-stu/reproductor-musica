"""Lista de canciones para que el usuario marque el tempo a mano (tap-tempo).

~40 canciones donde algún tramo difiere más del 8 % del BPM global (las que decidirían el
cambio 8 % / 5 % y el uso del BPM por tramo) + 10 al azar de las restantes (semilla 2026).
Salida: tap_tempo_lista.csv con columnas vacías para el tempo marcado (permite dos valores
plausibles). No incluye el BPM calculado por tramo en la hoja de captura para no sesgar:
se guarda aparte en tap_tempo_clave.csv.
"""
import csv, json, random, os
d = json.load(open('export/library.json'))
L = d if isinstance(d, list) else d['songs']
L = [s for s in L if not s.get('is_audiobook') and s.get('bpm')]
def dev(s):
    g = s['bpm']
    v = [abs(t['bpm'] - g) / g for t in s.get('tempo_sections', []) if t.get('bpm')]
    return max(v) if v else 0.0
dif = sorted([s for s in L if dev(s) > 0.08], key=lambda s: -dev(s))
rng = random.Random(2026)
sel_dif = dif[:40]
resto = [s for s in L if s not in sel_dif]
sel = sel_dif + rng.sample(resto, 10)
rng.shuffle(sel)  # mezclados, para que no se sepa cuáles son del grupo difícil
with open('tap_tempo_lista.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f); w.writerow(['n', 'id', 'archivo', 'artista', 'titulo', 'tempo_marcado_1', 'tempo_marcado_2', 'dudas'])
    for i, s in enumerate(sel, 1): w.writerow([i, s['id'], s['file'], s['artist'], s['title'], '', '', ''])
with open('tap_tempo_clave.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f); w.writerow(['n', 'id', 'grupo', 'bpm_global', 'desviacion_max_tramo', 'bpm_tramos'])
    for i, s in enumerate(sel, 1):
        w.writerow([i, s['id'], 'tramo_difiere' if s in sel_dif else 'azar', s['bpm'], round(dev(s), 3),
                    ';'.join(str(t['bpm']) for t in s.get('tempo_sections', []) if t.get('bpm'))])
print(len(L), 'canciones con BPM;', len(dif), 'con tramo >8 %;', len(sel), 'en la lista')
