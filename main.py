Here is the complete `main.py` ready to pair with your all-in-one `Dockerfile` (`gunicorn ... main:app` on port `8000`).

```python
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

# Server-side recording storage & safety limits
RECORDINGS_DIR = "/tmp/radio_recordings"
os.makedirs(RECORDINGS_DIR, exist_ok=True)
MAX_RECORD_BYTES = 100 * 1024 * 1024  # 100 MB safety cap
MAX_FILE_AGE_SECONDS = 3600 * 4     # 4 hours auto-cleanup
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
            with urllib.request.urlopen(req, timeout=10) as response:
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
    def build_command():
        return [
            "ffmpeg",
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

    while True:
        if stop_event and stop_event.is_set():
            break
        try:
            for chunk in run_ffmpeg(build_command()):
                if stop_event and stop_event.is_set():
                    break
                yield chunk
        except Exception as e:
            print("FFmpeg error:", e)
        if stop_event and stop_event.is_set():
            break
        time.sleep(1)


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
        cmd = [
            "ffmpeg",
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
                padding: 8px;
                padding-bottom: 185px;
            }
            h2 {
                font-size: 19px;
                margin: 6px 0 6px;
                color: #00ff00;
                letter-spacing: 0.5px;
            }
            .count-badge {
                font-size: 12px;
                color: #ffff00;
                margin-bottom: 10px;
            }
            .filters-bar {
                display: flex;
                flex-wrap: wrap;
                justify-content: center;
                gap: 6px;
                margin: 0 auto 10px;
                max-width: 900px;
            }
            .filters-bar input,
            .filters-bar select {
                background: #111;
                color: #ffff00;
                border: 1px solid #00ff00;
                border-radius: 4px;
                padding: 7px 10px;
                font-family: monospace;
                font-size: 12px;
                outline: none;
            }
            .filters-bar input { flex: 1 1 170px; min-width: 140px; }
            .filters-bar select { flex: 1 1 125px; min-width: 115px; }
            .action-bar {
                display: flex;
                flex-wrap: wrap;
                justify-content: center;
                gap: 6px;
                margin-bottom: 10px;
            }
            .action-btn {
                background: #111;
                color: #00ff00;
                border: 1px solid #00ff00;
                padding: 7px 11px;
                font-family: monospace;
                font-size: 12px;
                font-weight: bold;
                border-radius: 4px;
                cursor: pointer;
            }
            .action-btn.random {
                background: #002200;
                color: #ffff00;
                border-color: #ffff00;
            }
            .action-btn.active {
                background: #ff9900;
                color: #000;
                border-color: #ff9900;
            }
            .scroll-wrapper {
                display: flex;
                align-items: center;
                gap: 6px;
                max-width: 100%;
                margin: 0 auto 10px;
            }
            .scroll-arrow {
                background: #111;
                color: #ffff00;
                border: 1px solid #00ff00;
                border-radius: 6px;
                width: 32px;
                height: 220px;
                font-size: 18px;
                font-weight: bold;
                cursor: pointer;
                flex-shrink: 0;
            }
            .scroll-arrow:hover {
                background: #003300;
            }
            .icon-grid {
                display: grid;
                grid-auto-flow: column;
                grid-template-rows: repeat(2, 1fr);
                grid-auto-columns: 112px;
                gap: 10px;
                overflow-x: auto;
                overflow-y: hidden;
                scroll-behavior: smooth;
                padding: 8px 6px 14px;
                flex: 1;
                -webkit-overflow-scrolling: touch;
            }
            .icon-grid::-webkit-scrollbar {
                height: 8px;
            }
            .icon-grid::-webkit-scrollbar-track {
                background: #111;
            }
            .icon-grid::-webkit-scrollbar-thumb {
                background: #00aa00;
                border-radius: 4px;
            }
            .icon-tile {
                background: #111;
                border: 1px solid #00aa00;
                border-radius: 10px;
                padding: 8px 6px;
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: space-between;
                cursor: pointer;
                user-select: none;
                transition: border-color 0.15s, background 0.15s;
            }
            .icon-tile:hover {
                border-color: #ffff00;
                background: #191919;
            }
            .icon-tile.playing {
                border: 2px solid #ffff00;
                background: #002a00;
            }
            .radio-badge {
                width: 50px;
                height: 50px;
                border-radius: 50%;
                border: 2px solid #00ff00;
                display: flex;
                align-items: center;
                justify-content: center;
                color: #fff;
                font-size: 14px;
                font-weight: bold;
                letter-spacing: 0.5px;
                margin-bottom: 6px;
                position: relative;
            }
            .icon-tile.playing .radio-badge {
                border-color: #ffff00;
                box-shadow: 0 0 8px #ffff00;
            }
            .tile-title {
                color: #ffff00;
                font-size: 11px;
                font-weight: bold;
                line-height: 1.2;
                text-align: center;
                max-width: 100%;
                overflow: hidden;
                display: -webkit-box;
                -webkit-line-clamp: 2;
                -webkit-box-orient: vertical;
                margin-bottom: 3px;
            }
            .tile-meta {
                color: #00dd00;
                font-size: 9px;
                line-height: 1.15;
                text-align: center;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
                max-width: 100%;
            }
            #player {
                position: fixed;
                bottom: 0;
                left: 0;
                width: 100%;
                background: #111;
                border-top: 2px solid #00ff00;
                padding: 6px 4px;
                z-index: 1000;
            }
            video {
                width: 92%;
                max-width: 480px;
                max-height: 92px;
                background: #000;
            }
            .info {
                font-size: 11px;
                color: #00ff00;
                margin: 3px 0;
            }
            .player-controls {
                display: flex;
                justify-content: center;
                align-items: center;
                flex-wrap: wrap;
                gap: 6px;
                margin: 4px 0;
            }
            .player-controls button {
                background: #222;
                color: #fff;
                border: 1px solid #00ff00;
                padding: 4px 9px;
                font-family: monospace;
                font-size: 12px;
                border-radius: 3px;
                cursor: pointer;
            }
            .player-controls button.recording {
                background: #990000;
                border-color: #ff4444;
                color: #ffff00;
                font-weight: bold;
            }
        </style>
    </head>
    <body>
        <h2>All India Radio &mdash; Akashvani</h2>
        <div class="count-badge" id="stationCount">Showing {{ all_stations|length }} of {{ all_stations|length }} stations</div>

        <div class="filters-bar">
            <input type="text" id="searchInput" placeholder="Search AIR station..." oninput="applyFilters()">
            <select id="stateFilter" onchange="applyFilters()">
                <option value="">All States</option>
                {% for st in states_list %}
                    <option value="{{ st }}">{{ st }}</option>
                {% endfor %}
            </select>
            <select id="languageFilter" onchange="applyFilters()">
                <option value="">All Languages</option>
                {% for lg in languages_list %}
                    <option value="{{ lg }}">{{ lg }}</option>
                {% endfor %}
            </select>
        </div>

        <div class="action-bar">
            <button class="action-btn random" onclick="playRandom()">Random [0]</button>
            <button class="action-btn" id="autoPlayBtn" onclick="toggleAutoPlay()">Auto-Play: ON</button>
            <button class="action-btn" id="modeBtn" onclick="toggleNokiaMode()">Nokia Vid: OFF</button>
            <button class="action-btn" onclick="resetFilters()">Reset</button>
        </div>

        <div class="scroll-wrapper">
            <button class="scroll-arrow" onclick="scrollGrid(-360)" aria-label="Scroll Left">&lt;</button>
            <div class="icon-grid" id="stationGrid">
                {% for s in all_stations %}
                    <div class="icon-tile"
                         id="tile-{{ s.id }}"
                         data-id="{{ s.id }}"
                         data-title="{{ s.title }}"
                         data-state="{{ s.state }}"
                         data-language="{{ s.language }}"
                         onclick="play('{{ s.id }}', nokiaVidMode)"
                         title="{{ s.title }} ({{ s.state }} | {{ s.language }})">
                        <div class="radio-badge" style="background: {{ s.icon_color }};">
                            {{ s.icon_text }}
                        </div>
                        <div class="tile-title">{{ s.title }}</div>
                        <div class="tile-meta">{{ s.language }}</div>
                    </div>
                {% endfor %}
            </div>
            <button class="scroll-arrow" onclick="scrollGrid(360)" aria-label="Scroll Right">&gt;</button>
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
            <div class="info">0=Random | *=Rec | 2/Left=Prev 5=Pause 8/Right=Next #=Hide</div>
        </div>

        <script>
            const allStations = {{ all_stations|tojson }};
            let filteredStations = allStations.slice();
            let currentId = null;
            let autoPlayEnabled = true;
            let nokiaVidMode = false;
            let currentForceVideo = false;
            let activeRecId = null;

            const media = document.getElementById("media");
            const player = document.getElementById("player");
            const now = document.getElementById("nowPlaying");
            const playerCopyBtn = document.getElementById("playerCopyButton");
            const recordBtn = document.getElementById("recordButton");
            const grid = document.getElementById("stationGrid");
            const countEl = document.getElementById("stationCount");
            const autoPlayBtn = document.getElementById("autoPlayBtn");
            const modeBtn = document.getElementById("modeBtn");

            function updateAutoPlayBtn() {
                autoPlayBtn.textContent = autoPlayEnabled ? "Auto-Play: ON" : "Auto-Play: OFF";
                autoPlayBtn.classList.toggle("active", autoPlayEnabled);
            }

            function toggleAutoPlay() {
                autoPlayEnabled = !autoPlayEnabled;
                updateAutoPlayBtn();
                if (autoPlayEnabled && !currentId && filteredStations.length > 0) {
                    play(filteredStations[0].id, nokiaVidMode);
                }
            }

            function toggleNokiaMode() {
                nokiaVidMode = !nokiaVidMode;
                modeBtn.textContent = nokiaVidMode ? "Nokia Vid: ON" : "Nokia Vid: OFF";
                modeBtn.classList.toggle("active", nokiaVidMode);
                if (currentId) {
                    play(currentId, nokiaVidMode);
                }
            }

            function getPlaybackUrl(st, forceVideo) {
                if (forceVideo || nokiaVidMode) {
                    return "/stream-vid/" + encodeURIComponent(st.id);
                }
                return st.is_hls ? st.url : ("/stream/" + encodeURIComponent(st.id));
            }

            function scrollGrid(amount) {
                grid.scrollLeft += amount;
            }

            function applyFilters() {
                const q = document.getElementById("searchInput").value.toLowerCase().trim();
                const stFilter = document.getElementById("stateFilter").value;
                const lgFilter = document.getElementById("languageFilter").value;

                filteredStations = [];
                grid.querySelectorAll(".icon-tile").forEach(tile => {
                    const id = tile.getAttribute("data-id");
                    const title = (tile.getAttribute("data-title") || "").toLowerCase();
                    const state = tile.getAttribute("data-state") || "";
                    const lang = tile.getAttribute("data-language") || "";

                    const matchQ = !q || title.includes(q) || state.toLowerCase().includes(q) || lang.toLowerCase().includes(q);
                    const matchState = !stFilter || state === stFilter;
                    const matchLang = !lgFilter || lang === lgFilter;

                    if (matchQ && matchState && matchLang) {
                        tile.style.display = "flex";
                        const found = allStations.find(s => s.id === id);
                        if (found) filteredStations.push(found);
                    } else {
                        tile.style.display = "none";
                    }
                });

                countEl.textContent = `Showing ${filteredStations.length} of ${allStations.length} stations`;
                grid.scrollLeft = 0;

                if (autoPlayEnabled && filteredStations.length > 0 && !filteredStations.some(s => s.id === currentId)) {
                    play(filteredStations[0].id, nokiaVidMode);
                }
            }

            function resetFilters() {
                document.getElementById("searchInput").value = "";
                document.getElementById("stateFilter").value = "";
                document.getElementById("languageFilter").value = "";
                applyFilters();
            }

            function highlightTile(id) {
                grid.querySelectorAll(".icon-tile").forEach(t => t.classList.remove("playing"));
                const tile = document.getElementById("tile-" + id);
                if (tile) {
                    tile.classList.add("playing");
                    tile.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
                }
            }

            function play(id, forceVideo = false) {
                if (activeRecId) stopRecording();
                const st = allStations.find(s => s.id === id);
                if (!st) return;

                currentId = st.id;
                currentForceVideo = !!forceVideo || nokiaVidMode;
                media.src = getPlaybackUrl(st, currentForceVideo);
                media.play().catch(() => {});
                const tag = currentForceVideo ? "[VID] " : (st.is_hls ? "[HLS] " : "[MP3] ");
                now.textContent = `${tag}${st.title.toUpperCase()} (${st.state} | ${st.language})`;
                player.style.display = "block";
                playerCopyBtn.textContent = "Copy";
                highlightTile(st.id);
            }

            function playRandom() {
                const pool = filteredStations.length ? filteredStations : allStations;
                if (!pool.length) return;
                let idx = Math.floor(Math.random() * pool.length);
                if (pool.length > 1 && pool[idx].id === currentId) {
                    idx = (idx + 1) % pool.length;
                }
                play(pool[idx].id, nokiaVidMode);
            }

            function stepStation(delta) {
                const pool = filteredStations.length ? filteredStations : allStations;
                if (!pool.length) return;
                let idx = pool.findIndex(s => s.id === currentId);
                idx = idx === -1 ? 0 : (idx + delta + pool.length) % pool.length;
                play(pool[idx].id, nokiaVidMode);
            }

            function toggleRecord() {
                if (!currentId) return;
                activeRecId ? stopRecording() : startRecording();
            }

            function startRecording() {
                if (!currentId || activeRecId) return;
                const xhr = new XMLHttpRequest();
                xhr.open("GET", "/record/start/" + encodeURIComponent(currentId), true);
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
                if (!currentId) return;
                const st = allStations.find(s => s.id === currentId);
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
            if (autoPlayEnabled && filteredStations.length > 0) {
                play(filteredStations[0].id, nokiaVidMode);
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
```
