import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from flask import Flask, Response, jsonify, render_template_string, send_from_directory, url_for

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

    if "subprocess" not in sys.modules or not hasattr(sys.modules["subprocess"], "Popen"):
        subprocess = MockSubprocess()

app = Flask(__name__)

RECORDINGS_DIR = "/tmp/radio_recordings"
ICONS_DIR = "/tmp/radio_icons"
os.makedirs(RECORDINGS_DIR, exist_ok=True)
os.makedirs(ICONS_DIR, exist_ok=True)

MAX_RECORD_BYTES = 50 * 1024 * 1024
MAX_FILE_AGE_SECONDS = 3600 * 2
MAX_CONCURRENT_STREAMS = int(os.environ.get("MAX_CONCURRENT_STREAMS", "6"))
MAX_CONCURRENT_VID_STREAMS = int(os.environ.get("MAX_CONCURRENT_VID_STREAMS", "2"))

stream_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_STREAMS)
vid_stream_semaphore = threading.BoundedSemaphore(MAX_CONCURRENT_VID_STREAMS)

active_recordings = {}
recordings_lock = threading.Lock()
sync_lock = threading.Lock()
icon_fetch_lock = threading.Lock()
icon_attempted = set()

AIR_STATIONS = {}
RADIO_STATIONS = {}

GITHUB_JSON_URLS = [
    "https://raw.githubusercontent.com/codito/akashvani/master/stations.json",
    "https://raw.githubusercontent.com/codito/akashvani/main/stations.json",
]

ICON_COLORS = [
    "#1b5e20", "#0d47a1", "#4a148c", "#b71c1c", "#e65100",
    "#004d40", "#33691e", "#880e4f", "#3e2723", "#1a237e",
    "#006064", "#827717",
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
    cleaned = re.sub(r"\b(air|akashvani|all india radio|fm|radio)\b", "", title, flags=re.IGNORECASE).strip()
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", cleaned or title) if w]
    if not words:
        return "AIR"
    if len(words) == 1:
        return words[0][:3].upper()
    return (words[0][0] + words[1][0]).upper()


def make_icon_color(key: str) -> str:
    digest = hashlib.md5((key or "air").encode("utf-8")).hexdigest()
    return ICON_COLORS[int(digest[:4], 16) % len(ICON_COLORS)]


def icon_cache_path(station_id: str) -> str:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", station_id)
    return os.path.join(ICONS_DIR, f"{safe_id}.img")


def download_icon_bytes(url: str, dest_path: str) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (AIR Icon)"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if resp.status == 200 and ("image" in ctype or url.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".ico"))):
                data = resp.read(256 * 1024)
                if data:
                    with open(dest_path, "wb") as f:
                        f.write(data)
                    return True
    except Exception:
        pass
    return False


def fetch_station_icon_async(station_id: str, stream_url: str, meta_icon: str = ""):
    dest = icon_cache_path(station_id)
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return
    with icon_fetch_lock:
        if station_id in icon_attempted:
            return
        icon_attempted.add(station_id)

    def worker():
        if meta_icon and download_icon_bytes(meta_icon, dest):
            return
        parsed = urllib.parse.urlparse(stream_url or "")
        if parsed.scheme in ("http", "https") and parsed.netloc:
            download_icon_bytes(f"{parsed.scheme}://{parsed.netloc}/favicon.ico", dest)

    threading.Thread(target=worker, daemon=True).start()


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
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip()).strip("_").lower()
    return slug or "air_station"


def infer_state(name: str, raw_state: str = "") -> str:
    if raw_state and raw_state.strip():
        return raw_state.strip()
    low = (name or "").lower()
    for state, keywords in STATE_KEYWORDS.items():
        if any(kw in low for kw in keywords):
            return state
    return "National / Other"


def sync_radio_stations():
    RADIO_STATIONS.clear()
    for st_id, st_info in AIR_STATIONS.items():
        RADIO_STATIONS[st_id] = st_info["url"]


def extract_meta_icon(item: dict) -> str:
    for key in ("logo", "icon", "image", "thumb", "thumbnail", "artwork", "favicon"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def fetch_all_akashvani_stations():
    for url in GITHUB_JSON_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Flask AIR Player)"})
            with urllib.request.urlopen(req, timeout=6) as response:
                if response.status != 200:
                    continue
                data = json.loads(response.read().decode("utf-8"))
                extracted = []
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            name = (item.get("channel_name") or item.get("name") or item.get("title") or "").strip()
                            stream = (item.get("stream_url") or item.get("url") or item.get("stream") or "").strip()
                            state = item.get("state") or item.get("region") or ""
                            if name and stream:
                                extracted.append({
                                    "title": name,
                                    "url": stream,
                                    "state": infer_state(name, str(state)),
                                    "icon_url": extract_meta_icon(item),
                                })
                elif isinstance(data, dict):
                    for k, v in data.items():
                        if isinstance(v, str):
                            name = k.strip()
                            extracted.append({"title": name, "url": v.strip(), "state": infer_state(name), "icon_url": ""})
                        elif isinstance(v, dict):
                            name = (v.get("channel_name") or v.get("name") or k).strip()
                            stream = (v.get("stream_url") or v.get("url") or v.get("stream") or "").strip()
                            state = v.get("state") or v.get("region") or ""
                            if stream:
                                extracted.append({
                                    "title": name,
                                    "url": stream,
                                    "state": infer_state(name, str(state)),
                                    "icon_url": extract_meta_icon(v),
                                })
                return extracted
        except Exception as err:
            print(f"Note: Failed fetching from {url}: {err}")
    return []


def update_all_akashvani():
    with sync_lock:
        stations = fetch_all_akashvani_stations()
        if not stations:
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
                "icon_url": item.get("icon_url", ""),
                "icon_text": make_icon_text(item["title"]),
                "icon_color": make_icon_color(item["state"] + item["title"]),
            }
        AIR_STATIONS.clear()
        AIR_STATIONS.update(new_air_stations)
        sync_radio_stations()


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


def generate_ffmpeg_stream(url, stop_event=None):
    def build_command(is_amagi):
        base = [
            "ffmpeg",
            "-loglevel", "error",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "5",
        ]
        if is_amagi:
            base += [
                "-user_agent", "Mozilla/5.0",
                "-headers", "Referer: https://www.google.com\r\n",
                "-protocol_whitelist", "file,http,https,tcp,tls",
            ]
        base += ["-i", url]
        if is_amagi:
            base += ["-map", "a:0"]
        base += ["-vn", "-ac", "1", "-b:a", "64k", "-f", "mp3", "-"]
        return base

    def run_ffmpeg(cmd):
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=16384,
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

    is_amagi = "amagi.tv" in (url or "")
    retries = 0
    while retries < 3:
        if stop_event and stop_event.is_set():
            break
        got_data = False
        try:
            for chunk in run_ffmpeg(build_command(is_amagi)):
                if stop_event and stop_event.is_set():
                    break
                got_data = True
                yield chunk
            if not got_data and is_amagi:
                for chunk in run_ffmpeg(build_command(False)):
                    if stop_event and stop_event.is_set():
                        break
                    got_data = True
                    yield chunk
        except Exception as e:
            print("FFmpeg error:", e)
        if got_data:
            retries = 0
        else:
            retries += 1
        if stop_event and stop_event.is_set():
            break
        time.sleep(1)


def generate_stream(url, stop_event=None):
    if not stream_semaphore.acquire(timeout=5):
        return
    try:
        for chunk in generate_ffmpeg_stream(url, stop_event=stop_event):
            yield chunk
    finally:
        stream_semaphore.release()


@app.route("/health")
def health():
    return jsonify({"status": "ok", "stations": len(AIR_STATIONS)})


@app.route("/refresh")
def refresh_stations():
    threading.Thread(target=update_all_akashvani, daemon=True).start()
    return jsonify({"status": "refreshing", "stations": len(AIR_STATIONS)})


@app.route("/icon/<station_name>")
def station_icon(station_name):
    st_info = AIR_STATIONS.get(station_name)
    if not st_info:
        return "", 404
    dest = icon_cache_path(station_name)
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return send_from_directory(ICONS_DIR, os.path.basename(dest), mimetype="image/*")
    fetch_station_icon_async(station_name, st_info.get("url", ""), st_info.get("icon_url", ""))
    color = st_info.get("icon_color", "#1b5e20")
    text = st_info.get("icon_text", "AIR")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 44 44">'
        f'<circle cx="22" cy="22" r="20" fill="{color}" stroke="#ff0" stroke-width="2"/>'
        f'<text x="22" y="27" text-anchor="middle" fill="#fff" font-family="monospace" font-size="13" font-weight="bold">{text}</text>'
        f'</svg>'
    )
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=300"})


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
        if not vid_stream_semaphore.acquire(timeout=3):
            return
        cmd = [
            "ffmpeg",
            "-loglevel", "error",
            "-re",
            "-f", "lavfi",
            "-i", "color=c=black:s=128x96:r=5",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "5",
            "-i", url,
            "-map", "0:v:0",
            "-map", "1:a:0?",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-pix_fmt", "yuv420p",
            "-b:v", "64k",
            "-c:a", "aac",
            "-ac", "1",
            "-b:a", "64k",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "-f", "mp4",
            "-",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=16384)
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
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", st_title).strip("_") or "air_radio"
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
                for chunk in generate_ffmpeg_stream(url, stop_event=stop_event):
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
        "download_url": url_for("download_recording", filename=state["filename"]),
    })


@app.route("/download/<filename>")
def download_recording(filename):
    safe_filename = os.path.basename(filename)
    return send_from_directory(RECORDINGS_DIR, safe_filename, as_attachment=True)


@app.route("/")
def index():
    all_stations = []
    states_set = set()
    for st_id, st_info in AIR_STATIONS.items():
        state = st_info.get("state", "National / Other")
        states_set.add(state)
        all_stations.append({
            "id": st_id,
            "title": st_info["title"],
            "url": st_info["url"],
            "state": state,
            "icon_text": st_info.get("icon_text", "AIR"),
            "icon_color": st_info.get("icon_color", "#1b5e20"),
            "is_hls": is_hls_url(st_info["url"]),
        })
    states_list = sorted(states_set)

    html = """<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AIR 1.8"</title>
    <style>
        body { background: #000; color: #0f0; font-family: monospace; text-align: center; margin: 0; padding: 3px; padding-bottom: 118px; font-size: 11px; }
        .top { font-size: 12px; font-weight: bold; color: #ff0; margin: 2px 0; }
        .row { margin: 2px 0; }
        input, select { background: #111; color: #ff0; border: 1px solid #0f0; font-family: monospace; font-size: 10px; padding: 3px; max-width: 115px; }
        .btn { background: #111; color: #0f0; border: 1px solid #0f0; font-family: monospace; font-size: 10px; font-weight: bold; padding: 3px 5px; cursor: pointer; }
        .btn.on { background: #f90; color: #000; border-color: #f90; }
        .btn.rnd { background: #020; color: #ff0; border-color: #ff0; }
        .spot { display: table; width: 100%; max-width: 176px; margin: 4px auto; }
        .cell { display: table-cell; vertical-align: middle; }
        .arw { width: 22px; height: 96px; background: #111; color: #ff0; border: 1px solid #0f0; font-size: 14px; font-weight: bold; cursor: pointer; }
        .card { background: #111; border: 1px solid #0f0; padding: 4px; }
        .card.play { border-color: #ff0; background: #022; }
        .ico { width: 38px; height: 38px; border-radius: 50%; border: 1px solid #ff0; overflow: hidden; margin: 0 auto 3px; }
        .ico img { width: 38px; height: 38px; display: block; object-fit: cover; }
        .title { color: #ff0; font-size: 11px; font-weight: bold; line-height: 1.15; max-height: 26px; overflow: hidden; }
        .state { color: #0d0; font-size: 9px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .go { display: inline-block; margin-top: 3px; padding: 2px 8px; background: #030; color: #fff; border: 1px solid #0f0; font-size: 10px; font-weight: bold; }
        #bar { position: fixed; bottom: 0; left: 0; width: 100%; background: #111; border-top: 1px solid #0f0; padding: 2px 0; display: none; }
        #now { font-size: 9px; color: #ff0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding: 0 3px; }
        video { width: 96%; max-height: 54px; background: #000; }
        .pbtns .btn { padding: 2px 4px; font-size: 9px; }
        .pbtns .rec { background: #900; border-color: #f44; color: #ff0; }
        .keys { font-size: 8px; color: #0a0; }
    </style>
</head>
<body>
    <div class="top">AIR <span id="cnt">0/{{ all_stations|length }}</span></div>
    <div class="row">
        <input type="text" id="q" placeholder="Find" onkeyup="applyFilters()">
        <select id="st" onchange="applyFilters()">
            <option value="">State</option>
            {% for s in states_list %}<option value="{{ s }}">{{ s }}</option>{% endfor %}
        </select>
    </div>
    <div class="row">
        <button class="btn rnd" onclick="playRandom()">0:Rnd</button>
        <button class="btn" id="autoBtn" onclick="toggleAuto()">Auto:OFF</button>
        <button class="btn" id="vidBtn" onclick="toggleVid()">Vid:OFF</button>
        <button class="btn" onclick="resetFilters()">Clr</button>
    </div>

    <div class="spot">
        <div class="cell"><button class="arw" onclick="step(-1)">&lt;</button></div>
        <div class="cell card" id="card" onclick="playCurrent()">
            <div class="ico" id="icoBox"><img id="ico" src="" alt="AIR"></div>
            <div class="title" id="title">...</div>
            <div class="state" id="state">-</div>
            <div class="go" id="go">PLAY</div>
        </div>
        <div class="cell"><button class="arw" onclick="step(1)">&gt;</button></div>
    </div>

    <div id="bar">
        <div id="now"></div>
        <video id="media" controls autoplay playsinline></video>
        <div class="pbtns">
            <button class="btn" onclick="step(-1)">2</button>
            <button class="btn" onclick="step(1)">8</button>
            <button class="btn" id="recBtn" onclick="toggleRec()">*Rec</button>
            <button class="btn" id="cpyBtn" onclick="copyUrl()">Url</button>
        </div>
        <div class="keys">0=Rnd 2/8=Chg 5=Pau *=Rec #=Hid</div>
    </div>

    <script>
        var allStations = {{ all_stations|tojson }};
        var filtered = allStations.slice();
        var idx = 0, playingId = null, autoOn = false, vidOn = false, forceVid = false, recId = null;
        var media = document.getElementById("media"), bar = document.getElementById("bar");

        function syncBtns() {
            var a = document.getElementById("autoBtn"), v = document.getElementById("vidBtn");
            a.textContent = autoOn ? "Auto:ON" : "Auto:OFF";
            a.className = autoOn ? "btn on" : "btn";
            v.textContent = vidOn ? "Vid:ON" : "Vid:OFF";
            v.className = vidOn ? "btn on" : "btn";
        }

        function render() {
            var cnt = document.getElementById("cnt"), card = document.getElementById("card");
            if (!filtered.length) {
                cnt.textContent = "0/" + allStations.length;
                document.getElementById("title").textContent = "None";
                document.getElementById("state").textContent = "-";
                document.getElementById("go").textContent = "-";
                card.className = "cell card";
                return;
            }
            if (idx < 0 || idx >= filtered.length) idx = 0;
            var s = filtered[idx];
            cnt.textContent = (idx + 1) + "/" + filtered.length;
            document.getElementById("icoBox").style.background = s.icon_color || "#1b5e20";
            document.getElementById("ico").src = "/icon/" + encodeURIComponent(s.id);
            document.getElementById("title").textContent = s.title;
            document.getElementById("state").textContent = s.state;
            var isPlay = playingId === s.id;
            card.className = isPlay ? "cell card play" : "cell card";
            document.getElementById("go").textContent = isPlay ? "LIVE" : "PLAY";
        }

        function getUrl(s, fv) {
            if (fv || vidOn) return "/stream-vid/" + encodeURIComponent(s.id);
            return s.is_hls ? s.url : ("/stream/" + encodeURIComponent(s.id));
        }

        function playStation(s) {
            if (!s) return;
            if (recId) stopRec();
            playingId = s.id;
            forceVid = vidOn;
            media.src = getUrl(s, forceVid);
            media.load();
            try { var p = media.play(); if (p && p.catch) p.catch(function(){}); } catch (e) {}
            document.getElementById("now").textContent = (forceVid ? "[VID] " : (s.is_hls ? "[HLS] " : "[MP3] ")) + s.title;
            document.getElementById("cpyBtn").textContent = "Url";
            bar.style.display = "block";
            render();
        }

        function playCurrent() { if (filtered.length) playStation(filtered[idx]); }
        function step(d) {
            if (!filtered.length) return;
            idx = (idx + d + filtered.length) % filtered.length;
            render();
            if (autoOn || playingId) playStation(filtered[idx]);
        }
        function playRandom() {
            if (!filtered.length) return;
            var n = Math.floor(Math.random() * filtered.length);
            if (filtered.length > 1 && n === idx) n = (n + 1) % filtered.length;
            idx = n;
            playStation(filtered[idx]);
        }
        function toggleAuto() { autoOn = !autoOn; syncBtns(); if (autoOn && filtered.length) playStation(filtered[idx]); }
        function toggleVid() {
            vidOn = !vidOn;
            syncBtns();
            if (playingId) {
                var s = allStations.find(function(x){ return x.id === playingId; });
                if (s) playStation(s);
            }
        }
        function applyFilters() {
            var q = (document.getElementById("q").value || "").toLowerCase().trim();
            var st = document.getElementById("st").value;
            filtered = allStations.filter(function(s){
                return (!q || s.title.toLowerCase().indexOf(q) !== -1 || s.state.toLowerCase().indexOf(q) !== -1) && (!st || s.state === st);
            });
            idx = 0;
            render();
            if (autoOn && filtered.length) playStation(filtered[0]);
        }
        function resetFilters() { document.getElementById("q").value = ""; document.getElementById("st").value = ""; applyFilters(); }
        function toggleRec() { if (playingId) (recId ? stopRec() : startRec()); }
        function startRec() {
            var xhr = new XMLHttpRequest();
            xhr.open("GET", "/record/start/" + encodeURIComponent(playingId), true);
            xhr.onload = function() {
                if (xhr.status === 200) {
                    recId = JSON.parse(xhr.responseText).rec_id;
                    var b = document.getElementById("recBtn");
                    b.textContent = "*Stop"; b.className = "btn rec";
                }
            };
            xhr.send();
        }
        function stopRec() {
            var id = recId; recId = null;
            var b = document.getElementById("recBtn");
            b.textContent = "*Rec"; b.className = "btn";
            var xhr = new XMLHttpRequest();
            xhr.open("GET", "/record/stop/" + encodeURIComponent(id), true);
            xhr.onload = function() {
                if (xhr.status === 200) {
                    var d = JSON.parse(xhr.responseText);
                    if (d.download_url) window.location.href = d.download_url;
                }
            };
            xhr.send();
        }
        function copyUrl() {
            if (!playingId) return;
            var s = allStations.find(function(x){ return x.id === playingId; });
            if (!s) return;
            var u = new URL(getUrl(s, forceVid), window.location.origin).href;
            if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(u).catch(function(){});
            document.getElementById("cpyBtn").textContent = "OK";
        }
        document.addEventListener("keydown", function(e) {
            var t = document.activeElement ? document.activeElement.tagName : "";
            if (t === "INPUT" || t === "SELECT") return;
            if (e.key === "0") playRandom();
            else if (e.key === "2" || e.key === "ArrowLeft") step(-1);
            else if (e.key === "8" || e.key === "ArrowRight") step(1);
            else if (e.key === "5") media.paused ? media.play() : media.pause();
            else if (e.key === "*") toggleRec();
            else if (e.key === "#") bar.style.display = "none";
        });
        syncBtns();
        render();
    </script>
</body>
</html>"""
    return render_template_string(html, all_stations=all_stations, states_list=states_list)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), debug=False)
