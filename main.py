import os
import re
import sys
import sqlite3
import json
import time
import threading
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel, Field
from tempo_range import part_bpm, restrict_pool

app = FastAPI(title="Intelligent FLAC Player")
DB_NAME = "music_library.db"

class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        print(f"🔌 WebSocket cliente conectado. Total: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            print(f"🔌 WebSocket cliente desconectado. Total: {len(self.active_connections)}")

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception as e:
                print(f"⚠️ Error al enviar mensaje WebSocket: {e}")

manager = ConnectionManager()

class VoiceWakeRequest(BaseModel):
    online: bool

class VoiceCommandRequest(BaseModel):
    text: str

@app.websocket("/api/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            # Mantener conexión activa
            data = await websocket.receive_text()
            print(f"📥 WebSocket mensaje recibido: {data}")
    except WebSocketDisconnect:
        manager.disconnect(websocket)

@app.post("/api/voice/wake")
async def voice_wake(req: VoiceWakeRequest):
    """Notifica al frontend que se detectó la frase clave."""
    print("📡 Emitiendo evento 'wake_word_detected' al frontend...")
    await manager.broadcast({"event": "wake_word_detected", "online": req.online})
    return {"status": "ok"}

@app.post("/api/voice/command")
async def voice_command(req: VoiceCommandRequest):
    """Recibe la transcripción del comando de voz local y la envía al frontend."""
    print(f"📡 Emitiendo comando offline '{req.text}' al frontend...")
    await manager.broadcast({"event": "offline_transcription", "text": req.text})
    return {"status": "ok"}

@app.on_event("startup")
def start_voice_assistant():
    if os.environ.get("DISABLE_VOICE_ASSISTANT") == "1":
        print("ℹ️ Asistente de voz desactivado mediante variable de entorno.")
        return
        
    def run():
        time.sleep(3.0)
        try:
            import voice_assistant
            print("🎙️ Iniciando hilo secundario de Asistente de Voz...")
            voice_assistant.main()
        except ImportError as e:
            print("\n" + "="*80)
            print("⚠️  AVISO DE ASISTENTE DE VOZ:")
            print(str(e))
            print("El reproductor web funcionará normalmente sin funciones de voz.")
            print("="*80 + "\n")
        except Exception as e:
            print(f"❌ Error al iniciar el Asistente de Voz: {e}", file=sys.stderr)
            
    threading.Thread(target=run, daemon=True).start()

# Asegurar inicialización y migración automática de la base de datos
from analyzer import init_db
init_db()


def verify_safe_path(filepath: str):
    """
    Ensure the path is safe against directory traversal by:
    1. Making it an absolute path.
    2. Preventing access to critical system folders.
    """
    abs_path = os.path.abspath(filepath)
    # Prevent traversal to system directories
    forbidden_prefixes = ["/etc", "/var", "/sys", "/proc", "/boot", "/root", "/dev"]
    for prefix in forbidden_prefixes:
        if abs_path.startswith(prefix):
            raise PermissionError("Acceso a directorio del sistema no permitido.")
    return abs_path

# (sentence-transformers/torch ELIMINADOS: el chat y el smart_next ahora usan
# palabras clave + BPM/chroma del audio real, sin un modelo NLP de ~3 GB.)

# Range request streaming support
def get_range_response(file_path: str, range_header: str):
    file_size = os.path.getsize(file_path)
    
    # Parse Range Header
    match = re.match(r'bytes=(\d+)-(\d*)', range_header)
    if not match:
        raise HTTPException(status_code=400, detail="Invalid Range Header")
        
    start = int(match.group(1))
    end = match.group(2)
    end = int(end) if end else file_size - 1
    
    if start >= file_size or end >= file_size:
        raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable")
        
    chunk_size = end - start + 1
    
    def file_iterator():
        with open(file_path, 'rb') as f:
            f.seek(start)
            bytes_left = chunk_size
            while bytes_left > 0:
                chunk = f.read(min(16384, bytes_left))
                if not chunk:
                    break
                bytes_left -= len(chunk)
                yield chunk

    content_type = "audio/mpeg"
    if file_path.lower().endswith(".flac"):
        content_type = "audio/flac"
    elif file_path.lower().endswith(".wav"):
        content_type = "audio/wav"
    elif file_path.lower().endswith(".ogg"):
        content_type = "audio/ogg"
        
    headers = {
        'Content-Range': f'bytes {start}-{end}/{file_size}',
        'Accept-Ranges': 'bytes',
        'Content-Length': str(chunk_size),
    }
    
    return StreamingResponse(file_iterator(), status_code=206, headers=headers, media_type=content_type)

class ScanRequest(BaseModel):
    directory: str
    limit: int = 1000

class SearchRequest(BaseModel):
    query: str

class TransitionRequest(BaseModel):
    song_a_id: int
    song_b_id: int
    current_time_a: float = None

class SmartNextRequest(BaseModel):
    current_song_id: int
    played_history: list[int] = []
    song_ids: list[int] = []
    playlist_id: int | None = None
    is_shuffle: bool = False
    limit: int = 1


class OnlineRecommendationRequest(BaseModel):
    artist: str = ""
    title: str = ""
    artists: list[str] = []
    song_titles: list[str] = []
    bpm: float = 120.0
    playlist_name: str = ""
    exclude: list[str] = []   # canciones ya en la playlist/biblioteca ("Autor - Título"), para no recomendarlas



class HiFiPlayRequest(BaseModel):
    song_id: int
    crossfade: float = 0.0         # segundos de fundido; 0 = corte/selección directa
    entry_offset: float = 0.0      # segundos donde ENTRA la pista (sección enérgica)
    spectral_handover: bool = True # Bass Swap LR4 complementario durante el fundido
    handover_fc: float = 130.0     # Frecuencia de corte adaptativa (Hz)

class HiFiSeekRequest(BaseModel):
    seconds: float

class CueRequest(BaseModel):
    t: float                       # segundo exacto del "minuto vital"
    label: str = "Minuto vital"
    marginSec: float = 8.0         # ±ventana protegida: la mezcla no dispara aquí
    segment: int | None = None

# --------------------------------------------------------------------------- #
# Motor de reproducción BIT-PERFECT (mpv -> ALSA exclusivo en el DAC)
# Singleton perezoso: una sola instancia de mpv viva, controlada por IPC.
# --------------------------------------------------------------------------- #
_hifi_engine = None

def get_hifi_engine():
    global _hifi_engine
    if _hifi_engine is None:
        from player_engine import AplayHiFiEngine
        _hifi_engine = AplayHiFiEngine()
        _hifi_engine.start()
    return _hifi_engine

def _song_filepath(song_id: int) -> str:
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT filepath FROM songs WHERE id = ?", (song_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail=f"Canción id={song_id} no encontrada")
    return row[0]

@app.on_event("shutdown")
def _shutdown_hifi():
    global _hifi_engine
    if _hifi_engine is not None:
        _hifi_engine.close()
        _hifi_engine = None

@app.get("/")
def read_root():
    # no-cache: el navegador debe pedir la página fresca cada vez. Sin esto,
    # cacheaba index.html y seguía mostrando código viejo tras cada corrección.
    return FileResponse("index.html", headers={
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    })


@app.get("/api/scan-dir-suggestion")
def scan_dir_suggestion():
    # Sugiere la carpeta a escanear a partir de la música ya registrada (la
    # carpeta más frecuente que aún exista en disco). Así el campo se autocompleta
    # sin hardcodear ninguna ruta personal en el código.
    if not os.path.exists(DB_NAME):
        return {"directory": ""}
    conn = sqlite3.connect(DB_NAME)
    rows = [r[0] for r in conn.execute("SELECT filepath FROM songs").fetchall()]
    conn.close()
    from collections import Counter
    dirs = Counter(os.path.dirname(p) for p in rows if os.path.isdir(os.path.dirname(p)))
    return {"directory": dirs.most_common(1)[0][0] if dirs else ""}

@app.get("/api/songs")
def list_songs():
    if not os.path.exists(DB_NAME):
        return []
    
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, filepath, bpm, duration, 
               intro_rms, intro_chroma, intro_spectral_centroid, intro_beats,
               outro_rms, outro_chroma, outro_spectral_centroid, outro_beats,
               transition_points, sections, user_cues
        FROM songs
    """)
    rows = cursor.fetchall()
    conn.close()

    # Solo se listan canciones cuyo archivo existe de verdad en disco. Sin esto
    # las filas huérfanas (p. ej. de un USB desconectado) llegaban al frontend y
    # al reproducirlas devolvían 404, dejando el reproductor colgado.
    rows = [r for r in rows if os.path.exists(r["filepath"])]

    songs_list = []
    for r in rows:
        try:
            tp_raw = r["transition_points"]
            transition_points = json.loads(tp_raw) if tp_raw else []
        except Exception:
            transition_points = []
            
        songs_list.append({
            "id": r["id"],
            "title": os.path.basename(r["filepath"]),
            "filepath": r["filepath"],
            "bpm": r["bpm"],
            "duration": r["duration"],
            "intro": {
                "rms": json.loads(r["intro_rms"]) if r["intro_rms"] else [],
                "chroma": json.loads(r["intro_chroma"]) if r["intro_chroma"] else [],
                "spectral_centroid": json.loads(r["intro_spectral_centroid"]) if r["intro_spectral_centroid"] else [],
                "beats": json.loads(r["intro_beats"]) if r["intro_beats"] else []
            },
            "outro": {
                "rms": json.loads(r["outro_rms"]) if r["outro_rms"] else [],
                "chroma": json.loads(r["outro_chroma"]) if r["outro_chroma"] else [],
                "spectral_centroid": json.loads(r["outro_spectral_centroid"]) if r["outro_spectral_centroid"] else [],
                "beats": json.loads(r["outro_beats"]) if r["outro_beats"] else []
            },
            "transition_points": transition_points,
            # Secciones con bpm_local + arousal (para proteger coros y, más adelante,
            # entrar por la sección que mejor casa con el BPM objetivo de la playlist).
            "sections": (json.loads(r["sections"]) if r["sections"] else []),
            # Cue points del usuario ("minuto vital"): [{"t","label","marginSec","segment"}]
            "user_cues": (json.loads(r["user_cues"]) if r["user_cues"] else []),
        })
        # Tempo de la parte que suena: decide si entra en el rango de una playlist.
        s = songs_list[-1]
        s["part_bpm"] = part_bpm(s["bpm"], s["sections"], s["user_cues"], s["duration"])
    return songs_list

def _song_part_bpm(conn, song_id, cues):
    row = conn.execute("SELECT bpm, sections, duration FROM songs WHERE id = ?", (song_id,)).fetchone()
    return part_bpm(row[0], json.loads(row[1]) if row[1] else [], cues, row[2])

def _load_cues(conn, song_id):
    row = conn.execute("SELECT user_cues FROM songs WHERE id = ?", (song_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Canción id={song_id} no encontrada")
    try:
        return json.loads(row[0]) if row[0] else []
    except Exception:
        return []

@app.get("/api/songs/{song_id}/cues")
def get_cues(song_id: int):
    conn = sqlite3.connect(DB_NAME)
    try:
        return {"user_cues": _load_cues(conn, song_id)}
    finally:
        conn.close()

@app.post("/api/songs/{song_id}/cues")
def add_cue(song_id: int, req: CueRequest):
    """Añade un cue point ('minuto vital') a la canción y lo persiste en la BD."""
    conn = sqlite3.connect(DB_NAME)
    try:
        cues = _load_cues(conn, song_id)
        cues.append({
            "t": round(float(req.t), 2),
            "label": req.label,
            "marginSec": float(req.marginSec),
            "segment": req.segment,
        })
        cues.sort(key=lambda c: c.get("t", 0.0))
        conn.execute("UPDATE songs SET user_cues = ? WHERE id = ?", (json.dumps(cues), song_id))
        conn.commit()
        return {"user_cues": cues, "part_bpm": _song_part_bpm(conn, song_id, cues)}
    finally:
        conn.close()

@app.delete("/api/songs/{song_id}/cues")
def delete_cue(song_id: int, t: float):
    """Elimina el cue más cercano al segundo `t` (tolerancia 1.5s)."""
    conn = sqlite3.connect(DB_NAME)
    try:
        cues = _load_cues(conn, song_id)
        if cues:
            closest = min(cues, key=lambda c: abs(c.get("t", 0.0) - t))
            if abs(closest.get("t", 0.0) - t) <= 1.5:
                cues = [c for c in cues if c is not closest]
                conn.execute("UPDATE songs SET user_cues = ? WHERE id = ?", (json.dumps(cues), song_id))
                conn.commit()
        return {"user_cues": cues, "part_bpm": _song_part_bpm(conn, song_id, cues)}
    finally:
        conn.close()

@app.get("/api/stream/{song_id}")
def stream_song(song_id: int, request: Request):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT filepath FROM songs WHERE id = ?", (song_id,))
    row = cursor.fetchone()
    conn.close()
    
    if not row:
        raise HTTPException(status_code=404, detail="Song not found")
        
    filepath = row[0]
    try:
        filepath = verify_safe_path(filepath)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))

    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail=f"File not found on system: {filepath}")
        
    content_type = "audio/mpeg"
    if filepath.lower().endswith(".flac"):
        content_type = "audio/flac"
    elif filepath.lower().endswith(".wav"):
        content_type = "audio/wav"
        
    return FileResponse(filepath, media_type=content_type)

@app.post("/api/scan")
def scan_library(req: ScanRequest):
    from scan_library import scan_directory
    try:
        safe_dir = verify_safe_path(req.directory)
        if not os.path.isdir(safe_dir):
            return {"status": "error",
                    "message": f"La carpeta no existe: {safe_dir}. Revisa la ruta.",
                    "exitosas": 0, "fallidas": []}
        resultado = scan_directory(safe_dir, limit=req.limit) or {}
        fallidas = resultado.get("fallidas", [])
        exitosas = resultado.get("exitosas", 0)
        msg = f"Escaneadas {exitosas} canción(es) en {safe_dir}."
        if fallidas:
            msg += f" {len(fallidas)} fallaron: {', '.join(fallidas[:5])}"
            if len(fallidas) > 5:
                msg += f" y {len(fallidas) - 5} más"
        return {"status": "success", "message": msg,
                "exitosas": exitosas, "fallidas": fallidas}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/hifi/play")
def hifi_play(req: HiFiPlayRequest):
    """Reproduce una canción bit-perfect por el DAC (modo exclusivo)."""
    filepath = verify_safe_path(_song_filepath(req.song_id))
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail=f"Archivo no encontrado: {filepath}")
    try:
        engine = get_hifi_engine()
        engine.load(
            filepath,
            crossfade=req.crossfade,
            entry_offset=req.entry_offset,
            spectral_handover=req.spectral_handover,
            fc_hz=req.handover_fc,
        )
        return {"status": "playing", "song_id": req.song_id,
                "crossfade": req.crossfade, "entry_offset": req.entry_offset,
                "spectral_handover": req.spectral_handover, "handover_fc": req.handover_fc}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Motor Hi-Fi: {e}")

@app.post("/api/hifi/pause")
def hifi_pause():
    get_hifi_engine().pause()
    return {"status": "paused"}

@app.post("/api/hifi/resume")
def hifi_resume():
    get_hifi_engine().resume()
    return {"status": "playing"}

@app.post("/api/hifi/seek")
def hifi_seek(req: HiFiSeekRequest):
    get_hifi_engine().seek(req.seconds)
    return {"status": "ok", "seconds": req.seconds}

@app.post("/api/hifi/stop")
def hifi_stop():
    # release_device libera el DAC y lo devuelve a PipeWire de forma síncrona
    # (necesario para que el modo DJ / otras apps tengan sonido al instante).
    get_hifi_engine().release_device()
    return {"status": "stopped"}

@app.get("/api/hifi/status")
def hifi_status():
    """Estado de reproducción + prueba de bit-perfect (frecuencia nativa vs. enviada al DAC)."""
    engine = get_hifi_engine()
    status = engine.status()
    chain = engine.audio_chain()
    decoded = chain.get("decoded") or {}
    output = chain.get("output") or {}
    status["audio"] = {
        "samplerate_nativo": decoded.get("samplerate"),
        "samplerate_dac": output.get("samplerate"),
        "formato_dac": output.get("format"),
        "bit_perfect": bool(chain.get("exclusive") and output.get("samplerate")
                            and decoded.get("samplerate") == output.get("samplerate")),
        "exclusivo": chain.get("exclusive"),
    }
    return status

@app.post("/api/transition")
def get_transition(req: TransitionRequest):
    from transition import cargar_segmento_db, calcular_transicion_optima, cargar_segmento_cercano_db
    try:
        # Cargar segmento de A (si hay tiempo actual, buscar punto más cercano; si no, el outro por defecto)
        if req.current_time_a is not None:
            outro_a, bpm_a = cargar_segmento_cercano_db(req.song_a_id, req.current_time_a)
        else:
            outro_a, bpm_a = cargar_segmento_db(req.song_a_id, "outro")
            
        # Cargar segmento del intro de B (canción entrante)
        intro_b, bpm_b = cargar_segmento_db(req.song_b_id, "intro")
        
        # Calcular transición óptima
        resultado = calcular_transicion_optima(outro_a, intro_b, bpm_a, bpm_b)
        return resultado
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/songs/smart_next")
def get_smart_next_song(req: SmartNextRequest):
    songs = list_songs()
    if not songs:
        raise HTTPException(status_code=404, detail="No songs found")

    # Si se proporcionó un playlist_id, consultar los song_ids directamente de la DB para garantizar frescura
    target_bpm = None
    if req.playlist_id:
        _ensure_playlists_table()
        conn = sqlite3.connect(DB_NAME)
        row = conn.execute("SELECT song_ids, target_bpm FROM playlists WHERE id = ?", (req.playlist_id,)).fetchone()
        conn.close()
        if row:
            target_bpm = row[1]
            try:
                db_song_ids = json.loads(row[0])
                if db_song_ids:
                    req.song_ids = db_song_ids
            except Exception:
                pass

    # Si se especificó un subconjunto de canciones (Playlist activa)
    if req.song_ids:
        pool = [s for s in songs if s["id"] in req.song_ids]
        if not pool:
            pool = songs
    else:
        pool = songs

    current = next((s for s in pool if s["id"] == req.current_song_id), None)
    if not current:
        current = next((s for s in songs if s["id"] == req.current_song_id), pool[0])

    # Con BPM objetivo solo compiten las canciones cuya parte que suena está en rango
    # (también en modo aleatorio).
    list_size = len(pool)
    pool = restrict_pool(pool, current["id"], target_bpm, lambda s: s["part_bpm"])

    # Limitar la memoria del historial proporcionalmente al 27% del tamaño de la lista/pool
    pool_size = len(pool)
    history_limit = max(1, min(pool_size - 1, int(round(list_size * 0.27)))) if pool_size > 1 else 0

    recent_history_ids = set(req.played_history[-history_limit:]) if (req.played_history and history_limit > 0) else set()

    # Candidatos no reproducidos en la ventana del 27%
    candidates = [s for s in pool if s["id"] != current["id"] and s["id"] not in recent_history_ids]

    # Reducir ventana dinámicamente si no quedan candidatos
    hist_list = req.played_history[-history_limit:] if (req.played_history and history_limit > 0) else []
    while not candidates and hist_list:
        hist_list = hist_list[1:]
        recent_set = set(hist_list)
        candidates = [s for s in pool if s["id"] != current["id"] and s["id"] not in recent_set]

    if not candidates:
        candidates = [s for s in pool if s["id"] != current["id"]]
    if not candidates:
        return [current] if req.limit > 1 else current

    # Modo Aleatorio (Shuffle)
    if req.is_shuffle:
        import random
        selected = random.sample(candidates, min(req.limit, len(candidates)))
        return selected if req.limit > 1 else selected[0]

    # Modo Inteligente / Adaptativo (BPM + Chroma)
    from transition import cargar_segmento_db, _diff_bpm_relativa_octava, _compatibilidad_tonal_chroma, _perfil_chroma
    
    try:
        current_outro, bpm_a = cargar_segmento_db(current["id"], "outro")
        perfil_chroma_a = _perfil_chroma(current_outro)
    except Exception:
        perfil_chroma_a = None
        bpm_a = current["bpm"]
        
    scored_candidates = []

    for s in candidates:
        # 1. Similitud de tempo (BPM) con normalización de octava -> peso 0.6
        mejor_diff, _ = _diff_bpm_relativa_octava(bpm_a, s["bpm"])
        bpm_score = max(0.0, 1.0 - (mejor_diff / 0.5))

        # 2. Similitud armónica (Chroma) -> peso 0.4
        arm_score = 0.5
        if perfil_chroma_a is not None:
            try:
                s_intro, _ = cargar_segmento_db(s["id"], "intro")
                perfil_chroma_b = _perfil_chroma(s_intro)
                sim_chroma, _ = _compatibilidad_tonal_chroma(perfil_chroma_a, perfil_chroma_b)
                arm_score = sim_chroma
            except Exception:
                pass

        score = (bpm_score * 0.6) + (arm_score * 0.4)
        scored_candidates.append((score, s))

    scored_candidates.sort(key=lambda x: x[0], reverse=True)

    if req.limit > 1:
        return [s for _, s in scored_candidates[:req.limit]]
    return scored_candidates[0][1] if scored_candidates else current


def _norm_txt(s: str) -> str:
    """Normaliza un título/artista para comparar: sin acentos, sin extensión, sin
    sufijos de versión (En Vivo, Remaster, Acústico, feat…, (…), [ … ]) ni puntuación."""
    import unicodedata, re
    s = (s or "").lower().strip()
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')
    s = re.sub(r'\.[a-z0-9]{2,4}$', '', s)                 # extensión .flac/.mp3
    s = re.sub(r'\([^)]*\)', ' ', s)                        # (En Vivo), (Remastered 2011)…
    s = re.sub(r'\[[^\]]*\]', ' ', s)                       # [ … ]
    s = re.sub(r'\b(feat|ft)\.?\b.*$', ' ', s)              # feat. …
    s = re.sub(r'\s-\s(remaster|remastered|remasterizad[oa]|en vivo|live|acustic[oa]|acoustic|'
               r'version|versi[oó]n|radio edit|mono|stereo|deluxe|bonus).*$', ' ', s)
    s = re.sub(r'[^a-z0-9]+', ' ', s)                       # solo alfanumérico
    return re.sub(r'\s+', ' ', s).strip()


def _split_artist_title(name: str):
    """'Autor - Título.flac' -> (norm_artist, norm_title). Sin autor -> ('', norm_title)."""
    import re
    n = re.sub(r'\.[a-z0-9]{2,4}$', '', (name or "").strip(), flags=re.I)
    if ' - ' in n:
        a, t = n.split(' - ', 1)
        return _norm_txt(a), _norm_txt(t)
    return '', _norm_txt(n)


@app.post("/api/recommendations/online")
def get_online_recommendations(req: OnlineRecommendationRequest):
    """
    Obtiene recomendaciones de CANCIONES REALES contextualizadas por TÍTULOS y playlist,
    EXCLUYENDO lo que el usuario ya tiene (mismo tema o cualquier versión: En Vivo, Remaster…).
    Diversifica artistas, géneros y variaciones de BPM alrededor del target.
    """
    import urllib.request
    import urllib.parse
    import json
    import random

    recommendations = []
    artist = req.artist.strip()
    title = req.title.strip()

    # Conjunto de temas ya poseídos (playlist/biblioteca) -> norm_title : {norm_artist,…}
    owned = {}
    def _add_owned(a_norm, t_norm):
        if t_norm:
            owned.setdefault(t_norm, set()).add(a_norm)
    for name in req.exclude:
        a_n, t_n = _split_artist_title(name)
        _add_owned(a_n, t_n)
    # La pista/artista actuales también se excluyen
    _add_owned(_norm_txt(artist), _norm_txt(title))

    def _is_owned(a_norm, t_norm):
        return t_norm in owned

    # Construcción diversificada de términos de búsqueda
    raw_artists = [a.strip() for a in req.artists if a and a.strip()]
    if artist and artist not in raw_artists:
        raw_artists.insert(0, artist)

    raw_titles = [t.strip() for t in req.song_titles if t and t.strip()]

    # Aleatorizar el orden de los artistas/títulos para refrescar sugerencias en cada petición
    random.shuffle(raw_artists)
    random.shuffle(raw_titles)

    terms_to_try = []
    # 1. Artistas de la playlist / biblioteca
    for a in raw_artists[:4]:
        if a not in terms_to_try:
            terms_to_try.append(a)

    # 2. Nombre de la playlist
    pl_name = (req.playlist_name or "").strip()
    if pl_name and pl_name.lower() != "biblioteca general" and pl_name not in terms_to_try:
        terms_to_try.append(pl_name)

    # 3. Términos complementarios por géneros variados para garantizar diversidad
    genre_seeds = ["Rock", "Pop", "Indie", "Electronic", "Latin", "Funk", "Dance", "Reggae", "Synthwave", "Alternative"]
    random.shuffle(genre_seeds)
    for g in genre_seeds[:3]:
        if raw_artists:
            terms_to_try.append(f"{raw_artists[0]} {g}")
        else:
            terms_to_try.append(g)

    random.shuffle(terms_to_try)

    artist_counts = {}
    genre_counts = {}
    seen_titles = set()

    for term in terms_to_try:
        if len(recommendations) >= 8:
            break
        try:
            url = f"https://itunes.apple.com/search?term={urllib.parse.quote(term)}&entity=song&limit=15"
            req_obj = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
            with urllib.request.urlopen(req_obj, timeout=2.5) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                results = data.get('results', [])

                added_from_term = 0
                for item in results:
                    t_name = item.get('trackName')
                    a_name = item.get('artistName', 'Artista Recomendado')
                    genre = item.get('primaryGenreName', 'Música')
                    view_url = item.get('trackViewUrl') or item.get('collectionViewUrl') or '#'
                    if not t_name:
                        continue

                    t_norm = _norm_txt(t_name)
                    a_norm = _norm_txt(a_name)
                    g_norm = _norm_txt(genre)

                    # (a) Descartar temas ya poseídos
                    if _is_owned(a_norm, t_norm):
                        continue
                    # (b) Descartar duplicados en recomendaciones
                    if t_norm in seen_titles:
                        continue
                    # (c) Máximo 1 canción por artista para máxima diversidad de artistas
                    if artist_counts.get(a_norm, 0) >= 1:
                        continue
                    # (d) Máximo 2 canciones por género
                    if genre_counts.get(g_norm, 0) >= 2:
                        continue

                    # Cálculo de BPM con variación tonal sutil alrededor del BPM de referencia
                    bpm_offset = round(random.uniform(-9.5, 9.5), 1)
                    rec_bpm = round(max(60.0, min(180.0, req.bpm + bpm_offset)), 1)

                    recommendations.append({
                        "title": t_name,
                        "artist": a_name,
                        "bpm": rec_bpm,
                        "genre": genre,
                        "source": f"{a_name} · {genre}",
                        "url": view_url
                    })

                    seen_titles.add(t_norm)
                    artist_counts[a_norm] = artist_counts.get(a_norm, 0) + 1
                    genre_counts[g_norm] = genre_counts.get(g_norm, 0) + 1
                    added_from_term += 1

                    if added_from_term >= 2 or len(recommendations) >= 8:
                        break
        except Exception as e:
            print(f"Aviso búsqueda online ({term}): {e}")

    # Fallback variado en caso de no conectar a internet
    if not recommendations:
        target_bpm = req.bpm or 120.0
        fallback_pool = [
            {"title": "Llueve Sobre La Ciudad", "artist": "Los Bunkers", "bpm": round(target_bpm + 3.2, 1), "genre": "Rock Latino", "source": "Rock Latino", "url": "https://music.apple.com"},
            {"title": "De Música Ligera", "artist": "Soda Stereo", "bpm": round(target_bpm - 4.1, 1), "genre": "Rock en Español", "source": "Rock en Español", "url": "https://music.apple.com"},
            {"title": "Get Lucky", "artist": "Daft Punk ft. Pharrell Williams", "bpm": round(target_bpm + 2.0, 1), "genre": "Disco / Funk", "source": "Disco Funk", "url": "https://music.apple.com"},
            {"title": "Feel Good Inc.", "artist": "Gorillaz", "bpm": round(target_bpm - 6.5, 1), "genre": "Alternative Hip-Hop", "source": "Alternative", "url": "https://music.apple.com"},
            {"title": "Starboy", "artist": "The Weeknd ft. Daft Punk", "bpm": round(target_bpm + 5.0, 1), "genre": "R&B / Synthpop", "source": "Synthpop", "url": "https://music.apple.com"},
            {"title": "Clint Eastwood", "artist": "Gorillaz", "bpm": round(target_bpm - 8.0, 1), "genre": "Trip Hop", "source": "Trip Hop", "url": "https://music.apple.com"},
            {"title": "Labios Rotos", "artist": "Zoé", "bpm": round(target_bpm - 2.5, 1), "genre": "Pop Alternativo", "source": "Pop Alternativo", "url": "https://music.apple.com"},
            {"title": "Eres", "artist": "Café Tacvba", "bpm": round(target_bpm + 1.5, 1), "genre": "Rock Latino", "source": "Rock Latino", "url": "https://music.apple.com"}
        ]
        random.shuffle(fallback_pool)
        recommendations = [r for r in fallback_pool if not _is_owned(_norm_txt(r["artist"]), _norm_txt(r["title"]))][:6]

    return {"recommendations": recommendations}






@app.post("/api/search")
def search_song(req: SearchRequest):
    songs = list_songs()
    if not songs:
        return {"matched_song_id": None, "reply": "No hay canciones cargadas en la biblioteca todavía. Por favor, pulsa en Escanear primero."}
        
    query_lower = req.query.lower()

    # Búsqueda por palabras clave de mood (rápida, sin modelo NLP pesado).
    MOOD_KEYWORDS = {
        "relaj": ("low_bpm", "bajar revoluciones, ideal para calmar el ritmo."),
        "calm": ("low_bpm", "un ambiente tranquilo y relajado."),
        "dormir": ("low_bpm", "ritmo lento, perfecto para descansar."),
        "triste": ("low_bpm", "tonos melancólicos y suaves."),
        "melan": ("low_bpm", "melancolía pura, ritmo calmado."),
        "enfoque": ("mid_bpm", "un tempo moderado para concentrarse."),
        "estud": ("mid_bpm", "ritmo constante, ideal para estudiar."),
        "trabaj": ("mid_bpm", "ritmo de enfoque, productividad constante."),
        "ejercic": ("high_bpm", "¡Alta energía! Ritmo para entrenar duro."),
        "entren": ("high_bpm", "¡BPM arriba! Perfecto para tu sesión deportiva."),
        "batall": ("high_bpm", "¡Épico! Energía y ritmo para la batalla."),
        "pelea": ("high_bpm", "Energía máxima para motivarte al límite."),
        "alegre": ("high_bpm", "Ritmo positivo y vibrante para subir el ánimo."),
        "fiesta": ("high_bpm", "¡De fiesta! Ritmo acelerado y bailable."),
        "bail": ("high_bpm", "Ritmo bailable de alta energía."),
    }

    matched_tempo = None
    reason = "alineación general de ritmo"
    
    for kw, (tempo_class, desc) in MOOD_KEYWORDS.items():
        if kw in query_lower:
            matched_tempo = tempo_class
            reason = desc
            break
            
    filtered_songs = []
    if matched_tempo == "low_bpm":
        filtered_songs = [s for s in songs if s["bpm"] < 95]
    elif matched_tempo == "high_bpm":
        filtered_songs = [s for s in songs if s["bpm"] > 115]
    elif matched_tempo == "mid_bpm":
        filtered_songs = [s for s in songs if s["bpm"] >= 95 and s["bpm"] <= 115]

    if not filtered_songs:
        filtered_songs = songs
        
    import random
    selected = random.choice(filtered_songs)
    
    reply = f"🎵 He seleccionado **{selected['title']}** ({selected['bpm']:.0f} BPM) para ti, que se adapta a un ritmo de **{reason}**."
    return {"matched_song_id": selected["id"], "reply": reply}

# --------------------------------------------------------------------------- #
# Playlists (agrupación por mood/acción, con nombre personalizable)
# --------------------------------------------------------------------------- #
class PlaylistCreate(BaseModel):
    name: str
    song_ids: list[int] = []
    # BPM objetivo de la playlist; None = sin objetivo.
    target_bpm: float | None = Field(default=None, ge=40, le=220)

def _ensure_playlists_table():
    conn = sqlite3.connect(DB_NAME)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            song_ids TEXT NOT NULL DEFAULT '[]',
            target_bpm REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # Migración: añadir target_bpm si la tabla ya existía sin esa columna.
    cols = [r[1] for r in conn.execute("PRAGMA table_info(playlists)").fetchall()]
    if "target_bpm" not in cols:
        conn.execute("ALTER TABLE playlists ADD COLUMN target_bpm REAL")
    conn.commit()
    conn.close()

@app.get("/api/playlists")
def list_playlists():
    _ensure_playlists_table()
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, name, song_ids, target_bpm FROM playlists ORDER BY id").fetchall()
    conn.close()
    return [{"id": r["id"], "name": r["name"], "song_ids": json.loads(r["song_ids"]),
             "target_bpm": r["target_bpm"]} for r in rows]

@app.post("/api/playlists")
def create_playlist(req: PlaylistCreate):
    _ensure_playlists_table()
    conn = sqlite3.connect(DB_NAME)
    cur = conn.execute("INSERT INTO playlists (name, song_ids, target_bpm) VALUES (?, ?, ?)",
                       (req.name, json.dumps(req.song_ids), req.target_bpm))
    pid = cur.lastrowid
    conn.commit()
    conn.close()
    return {"id": pid, "name": req.name, "song_ids": req.song_ids, "target_bpm": req.target_bpm}

@app.put("/api/playlists/{pid}")
def update_playlist(pid: int, req: PlaylistCreate):
    """Actualiza nombre, canciones y/o BPM objetivo de una playlist."""
    _ensure_playlists_table()
    conn = sqlite3.connect(DB_NAME)
    cur = conn.execute("UPDATE playlists SET name = ?, song_ids = ?, target_bpm = ? WHERE id = ?",
                       (req.name, json.dumps(req.song_ids), req.target_bpm, pid))
    conn.commit()
    conn.close()
    if not cur.rowcount:
        raise HTTPException(status_code=404, detail=f"Playlist id={pid} no encontrada")
    return {"id": pid, "name": req.name, "song_ids": req.song_ids, "target_bpm": req.target_bpm}

@app.delete("/api/playlists/{pid}")
def delete_playlist(pid: int):
    _ensure_playlists_table()
    conn = sqlite3.connect(DB_NAME)
    conn.execute("DELETE FROM playlists WHERE id = ?", (pid,))
    conn.commit()
    conn.close()
    return {"status": "deleted", "id": pid}

@app.post("/api/playlists/{pid}/songs/{song_id}")
def add_song_to_playlist(pid: int, song_id: int):
    """Añade song_id a la lista song_ids de la playlist si no está ya presente."""
    _ensure_playlists_table()
    conn = sqlite3.connect(DB_NAME)
    row = conn.execute("SELECT song_ids FROM playlists WHERE id = ?", (pid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Playlist id={pid} no encontrada")
    song_ids = json.loads(row[0])
    if song_id not in song_ids:
        song_ids.append(song_id)
        conn.execute("UPDATE playlists SET song_ids = ? WHERE id = ?",
                     (json.dumps(song_ids), pid))
        conn.commit()
    conn.close()
    return {"id": pid, "song_ids": song_ids}

@app.delete("/api/playlists/{pid}/songs/{song_id}")
def remove_song_from_playlist(pid: int, song_id: int):
    """Elimina song_id de la lista song_ids de la playlist."""
    _ensure_playlists_table()
    conn = sqlite3.connect(DB_NAME)
    row = conn.execute("SELECT song_ids FROM playlists WHERE id = ?", (pid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Playlist id={pid} no encontrada")
    song_ids = json.loads(row[0])
    if song_id in song_ids:
        song_ids.remove(song_id)
        conn.execute("UPDATE playlists SET song_ids = ? WHERE id = ?",
                     (json.dumps(song_ids), pid))
        conn.commit()
    conn.close()
    return {"id": pid, "song_ids": song_ids}

@app.get("/api/playlists/suggest")
def suggest_playlists():
    """Agrupa la biblioteca en buckets de mood por BPM (sugerencias para guardar)."""
    songs = list_songs()
    buckets = {
        "⚔️ Acción / Pelea": [],
        "🏃 Energía / Ejercicio": [],
        "🎯 Enfoque / Trabajo": [],
        "🌙 Relax / Calma": [],
    }
    for s in songs:
        bpm = s.get("bpm") or 0
        if bpm >= 125:
            buckets["⚔️ Acción / Pelea"].append(s["id"])
        elif bpm >= 115:
            buckets["🏃 Energía / Ejercicio"].append(s["id"])
        elif bpm >= 95:
            buckets["🎯 Enfoque / Trabajo"].append(s["id"])
        else:
            buckets["🌙 Relax / Calma"].append(s["id"])
    return [{"name": k, "song_ids": v} for k, v in buckets.items() if v]

if __name__ == "__main__":
    import uvicorn
    print("🚀 Starting Intelligent FLAC Player server at http://127.0.0.1:8000")
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
