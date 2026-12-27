import subprocess
import time
import json
import urllib.request
import threading
import re
import os
import sys
import uuid
import hashlib
from flask import Flask, Response, render_template_string, url_for, send_from_directory, jsonify

# Mock subprocess fallback if required
if __name__ != "__main__":
    class MockProcess:
        def __init__(self): pass
        def kill(self): pass
        def terminate(self): pass
        def wait(self, timeout=None): return 0
        def stdout(self):
            yield b""

    class MockSubprocess:
        PIPE = 0
        DEVNULL = 1
        def Popen(self, *args, **kwargs): return MockProcess()

    if 'subprocess' not in sys.modules or not hasattr(sys.modules['subprocess'], 'Popen'):
        subprocess = MockSubprocess()

app = Flask(__name__)

# Server-side recording storage & Koyeb safety limits
RECORDINGS_DIR = "/tmp/radio_recordings"
os.makedirs(RECORDINGS_DIR, exist_ok=True)
MAX_RECORD_BYTES = 50 * 1024 * 1024   # 50 MB safety cap for small containers
MAX_FILE_AGE_SECONDS = 3600 * 2      # 2 hours auto-cleanup
MAX_CONCURRENT_STREAMS = int(os.environ.get("MAX_CONCURRENT_STREAMS", "4"))
MAX_CONCURRENT_VID_STREAMS = int(os.environ.get("MAX_CONCURRENT_VID_STREAMS", "1"))

stream_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_STREAMS)
vid_stream_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_VID_STREAMS)

active_recordings = {}
recordings_lock = threading.Lock()

# Exclusive All India Radio storage
AIR_STATIONS = {}
RADIO_STATIONS = {}

GITHUB_JSON_URLS = [
    "https://raw.githubusercontent.com/codito/akashvani/master/stations.json",
    "https://raw.githubusercontent.com/codito/akashvani/main/stations.json",
]

ICON_COLORS = [
    "#1b5e20", "#0d47a1", "#4a148c", "#b71c1c", "#e65100",
    "#004d40", "#33691e", "#880e4f", "#3e2723", "#1a237e",
    "#006064", "#827717"
]

LANGUAGE_KEYWORDS = [
    "Malayalam", "Hindi", "Tamil", "Telugu", "Kannada", "Bengali", "Marathi",
    "Gujarati", "Punjabi", "Odia", "Oriya", "Assamese", "Urdu", "Sanskrit",
    "Konkani", "Kashmiri", "Sindhi", "Nepali", "Manipuri", "Bodo", "Dogri",
    "Maithili", "Santali", "English", "Mizo", "Khasi", "Garo", "Rajasthani",
    "Bhojpuri", "Tulu", "Chhattisgarhi", "Haryanvi", "Kumaoni", "Garhwali"
]

STATE_KEYWORDS = {
    "Kerala": ["kerala", "kochi", "cochin", "trivandrum", "thiruvananthapuram", "kozhikode", "calicut", "thrissur", "kannur", "kollam", "manjeri", "devikulam", "alappuzha", "kottayam", "ananthapuri"],
    "Tamil Nadu": ["tamil", "chennai", "madras", "coimbatore", "madurai", "tiruchirappalli", "trichy", "tirunelveli", "nagercoil", "ooty", "salem", "kodai"],
    "Karnataka": ["karnataka", "bengaluru", "bangalore", "mysuru", "mysore", "mangaluru", "mangalore", "dharwad", "kalaburagi", "gulbarga", "hospet", "bhadravati", "madikeri", "hassan", "raichur"],
    "Andhra Pradesh": ["andhra", "vijayawada", "visakhapatnam", "vizag", "tirupati", "cuddapah", "kadapa", "kurnool", "ananthapur", "nellore", "markapur"],
    "Telangana": ["telangana", "hyderabad", "warangal", "nizamabad", "kothagudem", "adilabad"],
    "Maharashtra": ["maharashtra", "mumbai", "bombay", "pune", "nagpur", "aurangabad", "jalgaon", "ratnagiri", "sangli", "solapur", "parbhani", "akola", "kolhapur", "ahmednagar", "nashik"],
    "Gujarat": ["gujarat", "ahmedabad", "vadodara", "rajkot", "bhuj", "surat", "godhra", "himmatnagar", "ahwa"],
    "Delhi": ["delhi", "indraprastha", "national", "vividhbharati", "vividh bharati", "fm gold", "fm rainbow"],
    "West Bengal": ["west bengal", "kolkata", "calcutta", "siliguri", "kurseong", "murshidabad", "shantiniketan"],
    "Uttar Pradesh": ["uttar pradesh", "lucknow", "varanasi", "allahabad", "prayagraj", "gorakhpur", "agra", "mathura", "kanpur", "rampur", "bareilly", "jhansi", "faizabad"],
    "Rajasthan": ["rajasthan", "jaipur", "jodhpur", "udaipur", "bikaner", "kota", "ajmer", "barmer", "jaisalmer", "churu", "suratgarh", "alwar"],
    "Madhya Pradesh": ["madhya pradesh", "bhopal", "indore", "jabalpur", "gwalior", "chhatarpur", "rewa", "balaghat", "betul", "chhindwara", "khandwa", "sagar", "shahdol", "shivpuri"],
    "Bihar": ["bihar", "patna", "bhagalpur", "darbhanga", "sasaram", "purnea"],
    "Odisha": ["odisha", "orissa", "cuttack", "sambalpur", "jeypore", "berhampur", "baripada", "bolangir", "bhawanipatna", "rourkela", "puri", "joranda"],
    "Punjab": ["punjab", "jalandhar", "patiala", "bathinda", "amritsar"],
    "Haryana": ["haryana", "rohtak", "hisar", "kurukshetra"],
    "Jammu & Kashmir": ["jammu", "srinagar", "kashmir", "leh", "ladakh", "poonch", "kargil"],
    "Himachal Pradesh": ["himachal", "shimla", "dharamshala", "hamirpur", "kullu"],
    "Uttarakhand": ["uttarakhand", "dehradun", "almora", "pauri", "pithoragarh", "chamoli"],
    "Assam": ["assam", "guwahati", "dibrugarh", "silchar", "haflong", "diphu", "jorhat", "kokrajhar"],
    "Goa": ["goa", "panaji"],
    "Jharkhand": ["jharkhand", "ranchi", "jamshedpur", "daltonganj", "hazaribagh", "chaibasa"],
    "Chhattisgarh": ["chhattisgarh", "raipur", "ambikapur", "jagdalpur", "bilaspur", "raigarh"],
    "Manipur": ["manipur", "imphal"],
    "Meghalaya": ["meghalaya", "shillong", "tura", "jowai"],
    "Mizoram": ["mizoram", "aizawl", "lunglei"],
    "Nagaland": ["nagaland", "kohima", "mokokchung"],
    "Sikkim": ["sikkim", "gangtok"],
    "Tripura": ["tripura", "agartala", "kailashahar", "belonia"],
    "Arunachal Pradesh": ["arunachal", "itanagar", "pasighat", "tawang", "tezu", "ziro"],
    "Puducherry": ["puducherry", "pondicherry", "karaikal"],
    "Andaman & Nicobar": ["andaman", "port blair"],
    "Lakshadweep": ["lakshadweep", "kavaratti"],
    "Chandigarh": ["chandigarh"],
}


def is_hls_url(url: str) -> bool:
    return ".m3u8" in (url or "").lower()


def make_icon_text(title: str) -> str:
    cleaned = re.sub(r'\b(air|akashvani|all india radio|fm|radio)\b', '', title, flags=re.IGNORECASE).strip()
    words = [w for w in re.split(r'[^a-zA-Z0-9]+', cleaned or title) if w]
    if not words:
        return "AIR"
    if len(words) == 1:
        return words[0][:3].upper()
    return (words[0][0] + words[1][0]).upper()


def make_icon_color(key: str) -> str:
    digest = hashlib.md5((key or "air").encode("utf-8")).hexdigest()
    return ICON_COLORS[int(digest[:4], 16) % len(ICON_COLORS)]


def cleanup_old_recordings():
    now_ts = time.time()
    try:
        for fname in os.listdir(RECORDINGS_DIR):
            fpath = os.path.join(RECORDINGS_DIR, fname)
            if os.path.isfile(fpath):
                try:
                    if now_ts - os.path.getmtime(fpath) > MAX_FILE_AGE_SECONDS:
                        os.remove(fpath)
                except OSError:
                    pass
    except OSError:
        pass


def make_slug(name):
    slug = re.sub(r'[^a-zA-Z0-9]+', '_', name.strip()).strip('_').lower()
    return slug or "air_station"


def infer_state(name: str, raw_state: str = "") -> str:
    if raw_state and raw_state.strip():
        return raw_state.strip()
    low = (name or "").lower()
    for state, keywords in STATE_KEYWORDS.items():
        if any(kw in low for kw in keywords):
            return state
    return "National / Other"


def infer_language(name: str, raw_lang: str = "") -> str:
    if raw_lang and raw_lang.strip():
        return raw_lang.strip()
    low = (name or "").lower()
    for lang in LANGUAGE_KEYWORDS:
        if lang.lower() in low:
            return lang
    return "General"


def sync_radio_stations():
    RADIO_STATIONS.clear()
    for st_id, st_info in AIR_STATIONS.items():
        RADIO_STATIONS[st_id] = st_info["url"]


def fetch_all_akashvani_stations():
    for url in GITHUB_JSON_URLS:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Flask AIR Radio Player)"}
            )
            with urllib.request.urlopen(req, timeout=8) as response:
                if response.status == 200:
                    data = json.loads(response.read().decode("utf-8"))
                    extracted = []
                    if isinstance(data, list):
                        for item in data:
                            if isinstance(item, dict):
                                name = (item.get("channel_name") or item.get("name") or item.get("title") or "").strip()
                                stream = (item.get("stream_url") or item.get("url") or item.get("stream") or "").strip()
                                state = item.get("state") or item.get("region") or ""
                                lang = item.get("language") or item.get("lang") or ""
                                if name and stream:
                                    extracted.append({
                                        "title": name,
                                        "url": stream,
                                        "state": infer_state(name, str(state)),
                                        "language": infer_language(name, str(lang)),
                                    })
                    elif isinstance(data, dict):
                        for k, v in data.items():
                            if isinstance(v, str):
                                name = k.strip()
                                extracted.append({
                                    "title": name,
                                    "url": v.strip(),
                                    "state": infer_state(name),
                                    "language": infer_language(name),
                                })
                            elif isinstance(v, dict):
                                name = (v.get("channel_name") or v.get("name") or k).strip()
                                stream = (v.get("stream_url") or v.get("url") or v.get("stream") or "").strip()
                                state = v.get("state") or v.get("region") or ""
                                lang = v.get("language") or v.get("lang") or ""
                                if stream:
                                    extracted.append({
                                        "title": name,
                                        "url": stream,
                                        "state": infer_state(name, str(state)),
                                        "language": infer_language(name, str(lang)),
                                    })
                    return extracted
        except Exception as err:
            print(f"Note: Failed fetching from {url}: {err}")
    return []


def update_all_akashvani():
    stations = fetch_all_akashvani_stations()
    if not stations:
        print("Note: Could not fetch Akashvani stations from codito repo.")
        return

    new_air_stations = {}
    for item in stations:
        slug_base = make_slug(item["title"])
        slug = slug_base
        count = 1
        while slug in new_air_stations:
            count += 1
            slug = f"{slug_base}_{count}"
        new_air_stations[slug] = {
            "title": item["title"],
            "url": item["url"],
            "state": item["state"],
            "language": item["language"],
            "icon_text": make_icon_text(item["title"]),
            "icon_color": make_icon_color(item["state"] + item["title"]),
        }

    AIR_STATIONS.clear()
    AIR_STATIONS.update(new_air_stations)
    sync_radio_stations()
    print(f"Loaded {len(AIR_STATIONS)} All India Radio stations from GitHub.")


def schedule_periodic_updates(interval_hours=12):
    def worker():
        cleanup_old_recordings()
        update_all_akashvani()
        while True:
            time.sleep(interval_hours * 3600)
            cleanup_old_recordings()
            update_all_akashvani()

    threading.Thread(target=worker, daemon=True).start()


schedule_periodic_updates(interval_hours=12)


def generate_stream(url, stop_event=None):
    acquired = stream_semaphore.acquire(timeout=5)
    if not acquired:
        return

    def build_command():
        return [
            "ffmpeg",
            "-loglevel", "error",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "10",
            "-i", url,
            "-vn", "-ac", "1", "-b:a", "64k", "-f", "mp3", "-"
        ]

    def run_ffmpeg(cmd):
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=16384
        )
        try:
            while True:
                if stop_event and stop_event.is_set():
                    break
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                if proc.stdout:
                    proc.stdout.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass

    try:
        retries = 0
        while retries < 6:
            if stop_event and stop_event.is_set():
                break
            try:
                got_data = False
                for chunk in run_ffmpeg(build_command()):
                    if stop_event and stop_event.is_set():
                        break
                    got_data = True
                    yield chunk
                if got_data:
                    retries = 0
                else:
                    retries += 1
            except Exception as e:
                print("FFmpeg error:", e)
                retries += 1
            if stop_event and stop_event.is_set():
                break
            time.sleep(1)
    finally:
        stream_semaphore.release()


@app.route("/health")
def health():
    return jsonify({"status": "ok", "stations": len(AIR_STATIONS)})


@app.route("/stream/<station_name>")
def stream_station(station_name):
    url = RADIO_STATIONS.get(station_name)
    if not url:
        return "Station not found", 404
    return Response(
        generate_stream(url),
        mimetype="audio/mpeg",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Content-Type-Options": "nosniff",
            "Accept-Ranges": "none",
        },
    )


@app.route("/stream-vid/<station_name>")
def stream_video_radio(station_name):
    url = RADIO_STATIONS.get(station_name)
    if not url:
        return "Station not found", 404

    def generate_av():
        acquired = vid_stream_semaphore.acquire(timeout=3)
        if not acquired:
            return
        cmd = [
            "ffmpeg",
            "-loglevel", "error",
            "-re",
            "-f", "lavfi",
            "-i", "color=c=black:s=160x120:r=5",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "10",
            "-i", url,
            "-map", "0:v:0",
            "-map", "1:a:0?",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-pix_fmt", "yuv420p",
            "-b:v", "80k",
            "-c:a", "aac",
            "-ac", "1",
            "-b:a", "64k",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "-f", "mp4",
            "-"
        ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=16384
        )
        try:
            while True:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                if proc.stdout:
                    proc.stdout.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
            vid_stream_semaphore.release()

    return Response(
        generate_av(),
        mimetype="video/mp4",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Content-Type-Options": "nosniff",
            "Accept-Ranges": "none",
        },
    )


@app.route("/record/start/<station_name>")
def start_record_route(station_name):
    url = RADIO_STATIONS.get(station_name)
    if not url:
        return jsonify({"error": "Station not found"}), 404

    cleanup_old_recordings()
    st_title = AIR_STATIONS.get(station_name, {}).get("title", station_name)
    safe_name = re.sub(r'[^a-zA-Z0-9_-]+', '_', st_title).strip('_') or "air_radio"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    rec_id = uuid.uuid4().hex[:8]
    filename = f"{safe_name}_{stamp}_{rec_id}.mp3"
    filepath = os.path.join(RECORDINGS_DIR, filename)

    stop_event = threading.Event()
    state = {
        "id": rec_id,
        "filename": filename,
        "filepath": filepath,
        "bytes": 0,
        "stop_event": stop_event,
        "done": False,
    }

    def writer():
        try:
            with open(filepath, "wb") as f:
                for chunk in generate_stream(url, stop_event=stop_event):
                    if stop_event.is_set():
                        break
                    f.write(chunk)
                    with recordings_lock:
                        state["bytes"] += len(chunk)
                        if state["bytes"] >= MAX_RECORD_BYTES:
                            stop_event.set()
                            break
        finally:
            with recordings_lock:
                state["done"] = True

    with recordings_lock:
        active_recordings[rec_id] = state

    threading.Thread(target=writer, daemon=True).start()
    return jsonify({"rec_id": rec_id, "filename": filename})


@app.route("/record/stop/<rec_id>")
def stop_record_route(rec_id):
    with recordings_lock:
        state = active_recordings.get(rec_id)
    if not state:
        return jsonify({"error": "Recording not found"}), 404

    state["stop_event"].set()
    for _ in range(30):
        if state["done"]:
            break
        time.sleep(0.1)

    size = os.path.getsize(state["filepath"]) if os.path.exists(state["filepath"]) else 0
    return jsonify({
        "rec_id": rec_id,
        "filename": state["filename"],
        "bytes": size,
        "download_url": url_for("download_recording", filename=state["filename"])
    })


@app.route("/download/<filename>")
def download_recording(filename):
    safe_filename = os.path.basename(filename)
    return send_from_directory(RECORDINGS_DIR, safe_filename, as_attachment=True)


@app.route("/")
def index():
    all_stations = []
    states_set = set()
    languages_set = set()

    for st_id, st_info in AIR_STATIONS.items():
        state = st_info.get("state", "National / Other")
        lang = st_info.get("language", "General")
        states_set.add(state)
        languages_set.add(lang)
        all_stations.append({
            "id": st_id,
            "title": st_info["title"],
            "url": st_info["url"],
            "state": state,
            "language": lang,
            "icon_text": st_info.get("icon_text", "AIR"),
            "icon_color": st_info.get("icon_color", "#1b5e20"),
            "is_hls": is_hls_url(st_info["url"]),
        })

    states_list = sorted(states_set)
    languages_list = sorted(languages_set)

    html = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>All India Radio (Akashvani)</title>
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            * { box-sizing: border-box; }
            body {
                background: #000;
                color: #00ff00;
                font-family: monospace;
                text-align: center;
                margin: 0;
                padding: 6px;
                padding-bottom: 185px;
            }
            h2 { font-size: 16px; margin: 4px 0; color: #00ff00; }
            .count-badge { font-size: 11px; color: #ffff00; margin-bottom: 6px; }
            .filters-bar { display: flex; flex-wrap: wrap; justify-content: center; gap: 4px; margin: 0 auto 6px; max-width: 520px; }
            .filters-bar input, .filters-bar select { background: #111; color: #ffff00; border: 1px solid #00ff00; border-radius: 4px; padding: 5px 6px; font-family: monospace; font-size: 11px; outline: none; flex: 1 1 120px; }
            .action-bar { display: flex; flex-wrap: wrap; justify-content: center; gap: 4px; margin-bottom: 8px; }
            .action-btn { background: #111; color: #00ff00; border: 1px solid #00ff00; padding: 5px 8px; font-family: monospace; font-size: 11px; font-weight: bold; border-radius: 4px; cursor: pointer; }
            .action-btn.random { background: #002200; color: #ffff00; border-color: #ffff00; }
            .action-btn.active { background: #ff9900; color: #000; border-color: #ff9900; }
            .spotlight-wrap {
                display: flex;
                align-items: center;
                justify-content: center;
                gap: 6px;
                max-width: 360px;
                margin: 6px auto 10px;
            }
            .nav-arrow {
                background: #111;
                color: #ffff00;
                border: 1px solid #00ff00;
                border-radius: 8px;
                width: 44px;
                height: 150px;
                font-size: 22px;
                font-weight: bold;
                cursor: pointer;
                flex-shrink: 0;
            }
            .nav-arrow:active { background: #003300; }
            .single-tile {
                flex: 1;
                max-width: 240px;
                min-height: 150px;
                background: #111;
                border: 2px solid #00ff00;
                border-radius: 12px;
                padding: 12px 10px;
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                cursor: pointer;
                user-select: none;
            }
            .single-tile.playing { border-color: #ffff00; background: #002a00; }
            .radio-badge {
                width: 62px;
                height: 62px;
                border-radius: 50%;
                border: 2px solid #ffff00;
                display: flex;
                align-items: center;
                justify-content: center;
                color: #fff;
                font-size: 18px;
                font-weight: bold;
                margin-bottom: 8px;
            }
            .tile-title {
                color: #ffff00;
                font-size: 13px;
                font-weight: bold;
                line-height: 1.25;
                margin-bottom: 4px;
                word-break: break-word;
            }
            .tile-meta { color: #00dd00; font-size: 10px; margin-bottom: 8px; }
            .play-pill {
                background: #003300;
                color: #fff;
                border: 1px solid #00ff00;
                border-radius: 4px;
                padding: 4px 12px;
                font-size: 11px;
                font-weight: bold;
            }
            #player { position: fixed; bottom: 0; left: 0; width: 100%; background: #111; border-top: 2px solid #00ff00; padding: 6px 4px; z-index: 1000; }
            video { width: 92%; max-width: 460px; max-height: 90px; background: #000; }
            .info { font-size: 10px; color: #00ff00; margin: 2px 0; }
            .player-controls { display: flex; justify-content: center; align-items: center; flex-wrap: wrap; gap: 5px; margin: 3px 0; }
            .player-controls button { background: #222; color: #fff; border: 1px solid #00ff00; padding: 4px 8px; font-family: monospace; font-size: 11px; border-radius: 3px; cursor: pointer; }
            .player-controls button.recording { background: #990000; border-color: #ff4444; color: #ffff00; font-weight: bold; }
        </style>
    </head>
    <body>
        <h2>AIR &mdash; Akashvani</h2>
        <div class="count-badge" id="stationCount">0 / {{ all_stations|length }}</div>

        <div class="filters-bar">
            <input type="text" id="searchInput" placeholder="Search..." oninput="applyFilters()">
            <select id="stateFilter" onchange="applyFilters()">
                <option value="">All States</option>
                {% for st in states_list %}
                    <option value="{{ st }}">{{ st }}</option>
                {% endfor %}
            </select>
            <select id="languageFilter" onchange="applyFilters()">
                <option value="">All Langs</option>
                {% for lg in languages_list %}
                    <option value="{{ lg }}">{{ lg }}</option>
                {% endfor %}
            </select>
        </div>

        <div class="action-bar">
            <button class="action-btn random" onclick="playRandom()">Rand [0]</button>
            <button class="action-btn active" id="autoPlayBtn" onclick="toggleAutoPlay()">Auto: ON</button>
            <button class="action-btn active" id="modeBtn" onclick="toggleNokiaMode()">Vid: ON</button>
            <button class="action-btn" onclick="resetFilters()">Reset</button>
        </div>

        <div class="spotlight-wrap">
            <button class="nav-arrow" onclick="stepStation(-1)" aria-label="Previous">&lt;</button>
            <div class="single-tile" id="spotlightTile" onclick="playCurrent(true)">
                <div class="radio-badge" id="tileBadge" style="background:#1b5e20;">AIR</div>
                <div class="tile-title" id="tileTitle">No stations</div>
                <div class="tile-meta" id="tileMeta">-</div>
                <div class="play-pill" id="tileAction">Play</div>
            </div>
            <button class="nav-arrow" onclick="stepStation(1)" aria-label="Next">&gt;</button>
        </div>

        <div id="player" style="display:none;">
            <div class="info" id="nowPlaying"></div>
            <video id="media" controls autoplay playsinline></video>
            <div class="player-controls">
                <button onclick="stepStation(-1)">Prev [2]</button>
                <button onclick="stepStation(1)">Next [8]</button>
                <button onclick="toggleRecord()" id="recordButton">Rec [*]</button>
                <button onclick="copyUrl()" id="playerCopyButton">Copy</button>
            </div>
            <div class="info">0=Rand | *=Rec | 2/Left=Prev 5=Pause 8/Right=Next #=Hide</div>
        </div>

        <script>
            const allStations = {{ all_stations|tojson }};
            let filteredStations = allStations.slice();
            let viewIndex = 0;
            let playingId = null;
            let autoPlayEnabled = true;
            let nokiaVidMode = true;
            let currentForceVideo = true;
            let activeRecId = null;

            const media = document.getElementById("media");
            const player = document.getElementById("player");
            const now = document.getElementById("nowPlaying");
            const playerCopyBtn = document.getElementById("playerCopyButton");
            const recordBtn = document.getElementById("recordButton");
            const countEl = document.getElementById("stationCount");
            const autoPlayBtn = document.getElementById("autoPlayBtn");
            const modeBtn = document.getElementById("modeBtn");
            const tileEl = document.getElementById("spotlightTile");
            const tileBadge = document.getElementById("tileBadge");
            const tileTitle = document.getElementById("tileTitle");
            const tileMeta = document.getElementById("tileMeta");
            const tileAction = document.getElementById("tileAction");

            function updateAutoPlayBtn() {
                autoPlayBtn.textContent = autoPlayEnabled ? "Auto: ON" : "Auto: OFF";
                autoPlayBtn.classList.toggle("active", autoPlayEnabled);
            }

            function updateModeBtn() {
                modeBtn.textContent = nokiaVidMode ? "Vid: ON" : "Vid: OFF";
                modeBtn.classList.toggle("active", nokiaVidMode);
            }

            function renderSpotlight() {
                if (!filteredStations.length) {
                    countEl.textContent = `0 / ${allStations.length}`;
                    tileBadge.textContent = "AIR";
                    tileBadge.style.background = "#333";
                    tileTitle.textContent = "No match";
                    tileMeta.textContent = "Reset filters";
                    tileAction.textContent = "-";
                    tileEl.classList.remove("playing");
                    return;
                }
                if (viewIndex < 0 || viewIndex >= filteredStations.length) viewIndex = 0;
                const st = filteredStations[viewIndex];
                countEl.textContent = `${viewIndex + 1} / ${filteredStations.length}`;
                tileBadge.textContent = st.icon_text || "AIR";
                tileBadge.style.background = st.icon_color || "#1b5e20";
                tileTitle.textContent = st.title;
                tileMeta.textContent = `${st.state} | ${st.language}`;
                const isPlaying = playingId === st.id;
                tileEl.classList.toggle("playing", isPlaying);
                tileAction.textContent = isPlaying ? "Playing" : (nokiaVidMode ? "Play Vid" : "Play");
            }

            function toggleAutoPlay() {
                autoPlayEnabled = !autoPlayEnabled;
                updateAutoPlayBtn();
                if (autoPlayEnabled && filteredStations.length > 0) {
                    playByIndex(viewIndex, nokiaVidMode);
                }
            }

            function toggleNokiaMode() {
                nokiaVidMode = !nokiaVidMode;
                updateModeBtn();
                renderSpotlight();
                if (playingId) {
                    const idx = allStations.findIndex(s => s.id === playingId);
                    if (idx !== -1) playStation(allStations[idx], nokiaVidMode);
                }
            }

            function getPlaybackUrl(st, forceVideo) {
                if (forceVideo || nokiaVidMode) {
                    return "/stream-vid/" + encodeURIComponent(st.id);
                }
                return st.is_hls ? st.url : ("/stream/" + encodeURIComponent(st.id));
            }

            function applyFilters() {
                const q = document.getElementById("searchInput").value.toLowerCase().trim();
                const stFilter = document.getElementById("stateFilter").value;
                const lgFilter = document.getElementById("languageFilter").value;

                filteredStations = allStations.filter(st => {
                    const matchQ = !q || st.title.toLowerCase().includes(q) || st.state.toLowerCase().includes(q) || st.language.toLowerCase().includes(q);
                    const matchState = !stFilter || st.state === stFilter;
                    const matchLang = !lgFilter || st.language === lgFilter;
                    return matchQ && matchState && matchLang;
                });

                viewIndex = 0;
                renderSpotlight();
                if (autoPlayEnabled && filteredStations.length > 0) {
                    playByIndex(0, nokiaVidMode);
                }
            }

            function resetFilters() {
                document.getElementById("searchInput").value = "";
                document.getElementById("stateFilter").value = "";
                document.getElementById("languageFilter").value = "";
                applyFilters();
            }

            function playStation(st, forceVideo = nokiaVidMode) {
                if (!st) return;
                if (activeRecId) stopRecording();
                playingId = st.id;
                currentForceVideo = !!forceVideo || nokiaVidMode;
                media.src = getPlaybackUrl(st, currentForceVideo);
                media.play().catch(() => {});
                const tag = currentForceVideo ? "[VID] " : (st.is_hls ? "[HLS] " : "[MP3] ");
                now.textContent = `${tag}${st.title.toUpperCase()}`;
                player.style.display = "block";
                playerCopyBtn.textContent = "Copy";
                renderSpotlight();
            }

            function playByIndex(idx, forceVideo = nokiaVidMode) {
                if (!filteredStations.length) return;
                viewIndex = (idx + filteredStations.length) % filteredStations.length;
                playStation(filteredStations[viewIndex], forceVideo);
            }

            function playCurrent(forceVideo = nokiaVidMode) {
                if (!filteredStations.length) return;
                playStation(filteredStations[viewIndex], forceVideo);
            }

            function playRandom() {
                if (!filteredStations.length) return;
                let idx = Math.floor(Math.random() * filteredStations.length);
                if (filteredStations.length > 1 && idx === viewIndex) {
                    idx = (idx + 1) % filteredStations.length;
                }
                playByIndex(idx, nokiaVidMode);
            }

            function stepStation(delta) {
                if (!filteredStations.length) return;
                const nextIdx = (viewIndex + delta + filteredStations.length) % filteredStations.length;
                viewIndex = nextIdx;
                renderSpotlight();
                if (autoPlayEnabled || playingId) {
                    playStation(filteredStations[viewIndex], nokiaVidMode);
                }
            }

            function toggleRecord() {
                if (!playingId) return;
                activeRecId ? stopRecording() : startRecording();
            }

            function startRecording() {
                if (!playingId || activeRecId) return;
                const xhr = new XMLHttpRequest();
                xhr.open("GET", "/record/start/" + encodeURIComponent(playingId), true);
                xhr.onload = function () {
                    if (xhr.status === 200) {
                        const data = JSON.parse(xhr.responseText);
                        activeRecId = data.rec_id;
                        recordBtn.textContent = "Stop [*]";
                        recordBtn.classList.add("recording");
                    }
                };
                xhr.send();
            }

            function stopRecording() {
                if (!activeRecId) return;
                const recId = activeRecId;
                activeRecId = null;
                recordBtn.textContent = "Rec [*]";
                recordBtn.classList.remove("recording");
                const xhr = new XMLHttpRequest();
                xhr.open("GET", "/record/stop/" + encodeURIComponent(recId), true);
                xhr.onload = function () {
                    if (xhr.status === 200) {
                        const data = JSON.parse(xhr.responseText);
                        if (data.download_url) window.location.href = data.download_url;
                    }
                };
                xhr.send();
            }

            function copyUrl() {
                if (!playingId) return;
                const st = allStations.find(s => s.id === playingId);
                if (!st) return;
                const fullUrl = new URL(getPlaybackUrl(st, currentForceVideo), window.location.origin).href;
                if (navigator.clipboard) navigator.clipboard.writeText(fullUrl).catch(() => {});
                playerCopyBtn.textContent = "Copied";
            }

            document.addEventListener("keydown", function (e) {
                if (document.activeElement && ["INPUT", "SELECT"].includes(document.activeElement.tagName)) return;
                if (e.key === "0") playRandom();
                else if (e.key === "*") toggleRecord();
                else if (e.key === "2" || e.key === "ArrowLeft") stepStation(-1);
                else if (e.key === "8" || e.key === "ArrowRight") stepStation(1);
                else if (e.key === "5") media.paused ? media.play().catch(() => {}) : media.pause();
                else if (e.key === "#") player.style.display = "none";
            });

            updateAutoPlayBtn();
            updateModeBtn();
            renderSpotlight();
            if (autoPlayEnabled && filteredStations.length > 0) {
                playByIndex(0, nokiaVidMode);
            }
        </script>
    </body>
    </html>
    """
    return render_template_string(
        html,
        all_stations=all_stations,
        states_list=states_list,
        languages_list=languages_list,
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    app.run(host="0.0.0.0", port=port, debug=False)
