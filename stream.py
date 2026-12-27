import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from flask import Flask, Response, jsonify, render_template_string, send_from_directory, url_for

# Mock subprocess fallback if required
if __name__ != "__main__":
    class MockProcess:
        def __init__(self):
            pass

        def kill(self):
            pass

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

        @property
        def stdout(self):
            return None

    class MockSubprocess:
        PIPE = 0
        DEVNULL = 1

        def Popen(self, *args, **kwargs):
            return MockProcess()

    if "subprocess" not in sys.modules or not hasattr(sys.modules["subprocess"], "Popen"):
        subprocess = MockSubprocess()

app = Flask(__name__)

RECORDINGS_DIR = "/tmp/radio_recordings"
CACHE_FILE = "/tmp/akashvani_cache.json"
os.makedirs(RECORDINGS_DIR, exist_ok=True)

MAX_RECORD_BYTES = 100 * 1024 * 1024  # 100 MB safety cap
MAX_FILE_AGE_SECONDS = 3600 * 4     # 4 hours auto-cleanup
SYNC_COOLDOWN_SECONDS = 15

active_recordings = {}
recordings_lock = threading.Lock()
stations_lock = threading.Lock()

GITHUB_JSON_URLS = [
    "https://raw.githubusercontent.com/codito/akashvani/master/stations.json",
    "https://raw.githubusercontent.com/codito/akashvani/main/stations.json",
]

STATION_CATEGORIES = {
    "air": {},
    "tv": {
        "safari_tv": {"title": "Safari TV", "url": "https://j78dp346yq5r-hls-live.5centscdn.com/safari/live.stream/chunks.m3u8"},
        "victers_tv": {"title": "Victers TV", "url": "https://932y4x26ljv8-hls-live.5centscdn.com/victers/tv.stream/victers/tv1/chunks.m3u8"},
        "kairali_we": {"title": "Kairali WE", "url": "https://yuppmedtaorire.akamaized.net/v1/master/a0d007312bfd99c47f76b77ae26b1ccdaae76cb1/wetv_nim_https/050522/wetv/playlist.m3u8"},
        "mazhavil_manorama": {"title": "Mazhavil Manorama", "url": "https://yuppmedtaorire.akamaized.net/v1/master/a0d007312bfd99c47f76b77ae26b1ccdaae76cb1/mazhavilmanorama_nim_https/050522/mazhavilmanorama/playlist.m3u8"},
        "24_news": {"title": "24 News", "url": "https://segment.yuppcdn.net/110322/channel24/playlist.m3u8"},
        "amrita_tv": {"title": "Amrita TV", "url": "https://ddash74r36xqp.cloudfront.net/master.m3u8"},
        "asianet_news": {"title": "Asianet News", "url": "https://amg13737-amg13737c1-amgplt0016.playout.now3.amagi.tv/playlist/amg13737-amg13737c1-amgplt0016/playlist.m3u8"},
        "media_one": {"title": "Media One", "url": "https://cdn-3.pishow.tv/live/1481/master.m3u8"},
        "manorama_news": {"title": "Manorama News", "url": "https://mmtvnews1.akamaized.net/v1/master/673630b269b766886555eebfddd4f27f3de3ab50/mmtvNewsCampaign1/index.m3u8"},
        "en_vivo": {"title": "RT En Vivo", "url": "https://rt-esp.rttv.com/dvr/rtesp/playlist_1600Kb.m3u8"},
    },
    "others": {
        "muthnabi_radio": {"title": "Muthnabi Radio", "url": "http://cast4.my-control-panel.com/proxy/muthnabi/stream"},
        "radio_nellikka": {"title": "Radio Nellikka", "url": "https://usa20.fastcast4u.com:2130/stream"},
        "radio_mattoli": {"title": "Radio Mattoli", "url": "https://cast1.my-control-panel.com/proxy/radiomattoli/stream"},
        "malayalam_1": {"title": "Malayalam 1", "url": "http://167.114.131.90:5412/stream"},
        "radio_digital_malayali": {"title": "Radio Digital Malayali", "url": "https://radio.digitalmalayali.in/listen/stream/radio.mp3"},
        "malayalam_90s": {"title": "Malayalam 90s", "url": "https://stream-159.zeno.fm/gm3g9amzm0hvv?zs-x-7jq8ksTOav9ZhlYHi9xw"},
        "aural_oldies": {"title": "Aural Oldies", "url": "https://stream-162.zeno.fm/tksfwb1mgzzuv?zs=SxeQj1-7R0alsZSWJie5eQ"},
        "radio_malayalam": {"title": "Radio Malayalam", "url": "https://radiomalayalamfm.com/radio/8000/radio.mp3"},
        "swaranjali": {"title": "Swaranjali", "url": "https://stream-161.zeno.fm/x7mve2vt01zuv?zs-D4nK05-7SSK2FZAsvumh2w"},
        "radio_beat_malayalam": {"title": "Radio Beat Malayalam", "url": "http://live.exertion.in:8050/radio.mp3"},
        "shahul_radio": {"title": "Shahul Radio", "url": "https://stream-150.zeno.fm/cynbm5ngx38uv?zs=Ktca5StNRWm-sdIR7GloVg"},
        "raja_radio": {"title": "Raja Radio", "url": "http://159.203.111.241:8026/stream"},
        "nonstop_hindi": {"title": "Nonstop Hindi", "url": "http://s5.voscast.com:8216/stream"},
        "motivational_series": {"title": "Motivational Series", "url": "http://104.7.66.64:8010"},
        "deenagers_radio": {"title": "Deenagers Radio", "url": "http://104.7.66.64:8003/"},
        "hajj_channel": {"title": "Hajj Channel", "url": "http://104.7.66.64:8005"},
        "abc_islam": {"title": "ABC Islam", "url": "http://s10.voscast.com:9276/stream"},
        "eram_fm": {"title": "Eram FM", "url": "http://icecast2.edisimo.com:8000/eramfm.mp3"},
        "al_sumood_fm": {"title": "Al Sumood FM", "url": "http://us3.internet-radio.com/proxy/alsumoodfm2020?mp=/stream"},
        "nur_ala_nur": {"title": "Nur Ala Nur", "url": "http://104.7.66.64:8011/"},
        "ruqya_radio": {"title": "Ruqya Radio", "url": "http://104.7.66.64:8004"},
        "seiyun_radio": {"title": "Seiyun Radio", "url": "http://s2.radio.co/s26c62011e/listen"},
        "noor_al_eman": {"title": "Noor Al Eman", "url": "http://edge.mixlr.com/channel/boaht"},
        "sam_yemen": {"title": "Sam Yemen", "url": "https://edge.mixlr.com/channel/kijwr"},
        "afaq": {"title": "Afaq", "url": "https://edge.mixlr.com/channel/rumps"},
        "alfasi_radio": {"title": "Alfasi Radio", "url": "https://qurango.net/radio/mishary_alafasi"},
        "tafsir_quran": {"title": "Tafsir Quran", "url": "https://radio.quranradiotafsir.com/9992/stream"},
        "sirat_al_mustaqim": {"title": "Sirat Al Mustaqim", "url": "http://104.7.66.64:8091/stream"},
        "river_nile_radio": {"title": "River Nile Radio", "url": "http://104.7.66.64:8087"},
        "quran_radio_cairo": {"title": "Quran Radio Cairo", "url": "http://n02.radiojar.com/8s5u5tpdtwzuv"},
        "quran_radio_nablus": {"title": "Quran Radio Nablus", "url": "http://www.quran-radio.org:8002/"},
        "al_nour": {"title": "Al Nour", "url": "http://audiostreaming.itworkscdn.com:9066/"},
        "allahu_akbar_radio": {"title": "Allahu Akbar Radio", "url": "http://66.45.232.132:9996/stream"},
        "omar_abdul_kafi_radio": {"title": "Omar Abdul Kafi Radio", "url": "http://104.7.66.64:8007"},
        "urdu_islamic_lecture": {"title": "Urdu Islamic Lecture", "url": "http://144.91.121.54:27001/channel_02.aac"},
        "hob_nabi": {"title": "Hob Nabi", "url": "http://216.245.210.78:8098/stream"},
        "sanaa_radio": {"title": "Sanaa Radio", "url": "http://dc5.serverse.com/proxy/pbmhbvxs/stream"},
        "rubat_ataq": {"title": "Rubat Ataq", "url": "http://stream.zeno.fm/5tpfc8d7xqruv"},
        "al_jazeera": {"title": "Al Jazeera", "url": "http://live-hls-audio-web-aja.getaj.net/VOICE-AJA/index.m3u8"},
        "oman_radio": {"title": "Oman Radio", "url": "https://partwota.cdn.mgmlcdn.com/omanrdoorg/omanrdo.stream_aac/chunklist.m3u8"},
        "radio_jornal": {"title": "Radio Jornal", "url": "https://player-ne10-radiojornal-app.stream.uol.com.br/live/radiojornalrecifeapp.m3u8"},
        "arabic": {"title": "Arabic Radio", "url": "https://live.arabicradio.net/hls/arabic.m3u8"},
    },
}

RADIO_STATIONS = {}
LAST_ERROR = ""
last_sync_attempt = 0.0


def is_hls_url(url: str) -> bool:
    return ".m3u8" in (url or "").lower()


def make_slug(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (name or "").strip()).strip("_").lower()
    return slug or "air_station"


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


def rebuild_flat_map_locked():
    RADIO_STATIONS.clear()
    for cat in STATION_CATEGORIES.values():
        for st_id, st_info in cat.items():
            RADIO_STATIONS[st_id] = st_info["url"]


def save_air_cache(air_dict: dict):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(air_dict, f)
    except OSError:
        pass


def load_air_cache() -> dict:
    try:
        if os.path.isfile(CACHE_FILE):
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def parse_stations_payload(data) -> list:
    extracted = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                name = (item.get("channel_name") or item.get("name") or item.get("title") or "").strip()
                stream = (item.get("stream_url") or item.get("url") or item.get("stream") or "").strip()
                if name and stream:
                    extracted.append((name, stream))
    elif isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, str) and v.strip():
                extracted.append((str(k).strip(), v.strip()))
            elif isinstance(v, dict):
                name = (v.get("channel_name") or v.get("name") or str(k)).strip()
                stream = (v.get("stream_url") or v.get("url") or v.get("stream") or "").strip()
                if name and stream:
                    extracted.append((name, stream))
    return extracted


def fetch_all_akashvani_stations() -> list:
    global LAST_ERROR
    errors = []
    for url in GITHUB_JSON_URLS:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Flask Radio Player)"},
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                if response.status != 200:
                    errors.append(f"{url}: HTTP {response.status}")
                    continue
                data = json.loads(response.read().decode("utf-8"))
                extracted = parse_stations_payload(data)
                if extracted:
                    LAST_ERROR = ""
                    return extracted
                errors.append(f"{url}: 0 parsed items")
        except Exception as err:
            errors.append(f"{url}: {err}")
    LAST_ERROR = " | ".join(errors)
    print(f"Note: Failed fetching Akashvani stations: {LAST_ERROR}")
    return []


def update_all_akashvani(force: bool = False):
    global last_sync_attempt
    now = time.time()
    with stations_lock:
        if not force and (now - last_sync_attempt) < SYNC_COOLDOWN_SECONDS and STATION_CATEGORIES["air"]:
            return
        last_sync_attempt = now

    extracted = fetch_all_akashvani_stations()
    if extracted:
        new_air = {}
        for name, stream_url in extracted:
            slug_base = make_slug(name)
            slug = slug_base
            count = 1
            while slug in new_air:
                count += 1
                slug = f"{slug_base}_{count}"
            new_air[slug] = {"title": name, "url": stream_url}

        save_air_cache(new_air)
        with stations_lock:
            STATION_CATEGORIES["air"] = new_air
            rebuild_flat_map_locked()
        print(f"Loaded {len(new_air)} Akashvani stations from GitHub.")
        return

    cached = load_air_cache()
    if cached:
        with stations_lock:
            if not STATION_CATEGORIES["air"]:
                STATION_CATEGORIES["air"] = cached
                rebuild_flat_map_locked()
        print(f"Loaded {len(cached)} Akashvani stations from cache.")


with stations_lock:
    cached_init = load_air_cache()
    if cached_init:
        STATION_CATEGORIES["air"] = cached_init
    rebuild_flat_map_locked()


def schedule_periodic_updates(interval_hours=12):
    def worker():
        cleanup_old_recordings()
        update_all_akashvani(force=True)
        while True:
            time.sleep(interval_hours * 3600)
            cleanup_old_recordings()
            update_all_akashvani(force=True)

    threading.Thread(target=worker, daemon=True).start()


schedule_periodic_updates(interval_hours=12)


def generate_stream(url, stop_event=None):
    def build_command(is_amagi):
        base = [
            "ffmpeg",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "10",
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
                chunk = proc.stdout.read(16384) if proc.stdout else b""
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

    is_amagi = "amagi.tv" in url
    while True:
        if stop_event and stop_event.is_set():
            break
        try:
            got_data = False
            for chunk in run_ffmpeg(build_command(is_amagi)):
                if stop_event and stop_event.is_set():
                    break
                got_data = True
                yield chunk
            if stop_event and stop_event.is_set():
                break
            if is_amagi and not got_data:
                for chunk in run_ffmpeg(build_command(False)):
                    if stop_event and stop_event.is_set():
                        break
                    yield chunk
        except Exception as e:
            print("FFmpeg error:", e)
        if stop_event and stop_event.is_set():
            break
        time.sleep(1)


@app.route("/health")
def health():
    with stations_lock:
        counts = {k: len(v) for k, v in STATION_CATEGORIES.items()}
    return jsonify({"status": "ok", "counts": counts, "error": LAST_ERROR})


@app.route("/refresh")
def refresh():
    threading.Thread(target=update_all_akashvani, kwargs={"force": True}, daemon=True).start()
    with stations_lock:
        counts = {k: len(v) for k, v in STATION_CATEGORIES.items()}
    return jsonify({"status": "refreshing", "counts": counts})


@app.route("/stream/<station_name>")
def stream_station(station_name):
    with stations_lock:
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
    with stations_lock:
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
            "-",
        ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=16384,
        )
        try:
            while True:
                chunk = proc.stdout.read(16384) if proc.stdout else b""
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
    with stations_lock:
        url = RADIO_STATIONS.get(station_name)
        st_title = station_name
        for cat in STATION_CATEGORIES.values():
            if station_name in cat:
                st_title = cat[station_name]["title"]
                break
    if not url:
        return jsonify({"error": "Station not found"}), 404

    cleanup_old_recordings()
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", st_title).strip("_") or "radio"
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
        "download_url": url_for("download_recording", filename=state["filename"]),
    })


@app.route("/download/<filename>")
def download_recording(filename):
    safe_filename = os.path.basename(filename)
    return send_from_directory(RECORDINGS_DIR, safe_filename, as_attachment=True)


@app.route("/")
def index():
    with stations_lock:
        need_fetch = not STATION_CATEGORIES["air"]
    if need_fetch:
        update_all_akashvani(force=False)

    with stations_lock:
        categories_snapshot = {
            k: dict(v) for k, v in STATION_CATEGORIES.items()
        }

    all_stations = []
    for cat_key, stations in categories_snapshot.items():
        for st_id, st_info in stations.items():
            all_stations.append({
                "id": st_id,
                "title": st_info["title"],
                "url": st_info["url"],
                "category": cat_key,
                "is_hls": is_hls_url(st_info["url"]),
            })

    html = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Keypad Radio</title>
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            body { background: black; color: lime; font-family: monospace; text-align: center; margin: 0; padding: 5px; padding-bottom: 165px; }
            h2 { font-size: 18px; margin: 8px 0 10px; color: #00ff00; }
            .search-box { margin-bottom: 10px; padding: 0 5px; }
            .search-box input { width: 92%; max-width: 450px; padding: 8px 12px; background: #111; color: yellow; border: 1px solid lime; border-radius: 4px; font-family: monospace; font-size: 13px; outline: none; }
            .tab-nav { display: flex; justify-content: center; gap: 6px; margin-bottom: 12px; position: sticky; top: 0; background: black; padding: 5px 0; z-index: 100; }
            .tab-btn { flex: 1; max-width: 140px; background: #111; color: lime; border: 1px solid lime; padding: 8px 4px; font-family: monospace; font-size: 12px; font-weight: bold; border-radius: 4px; cursor: pointer; }
            .tab-btn.active { background: #00ff00; color: black; }
            .random-bar { margin-bottom: 10px; display: flex; justify-content: center; gap: 6px; flex-wrap: wrap; }
            .random-btn { flex: 1; max-width: 310px; background: #002200; color: yellow; border: 1px solid yellow; padding: 9px; font-family: monospace; font-size: 13px; font-weight: bold; border-radius: 5px; cursor: pointer; }
            .mode-btn { background: #111; color: lime; border: 1px solid lime; padding: 9px 10px; font-family: monospace; font-size: 12px; font-weight: bold; border-radius: 5px; cursor: pointer; }
            .mode-btn.active { background: #ff9900; color: black; border-color: #ff9900; }
            .tab-pane { display: none; }
            .tab-pane.active { display: block; }
            .station-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: 8px; list-style: none; padding: 0; margin: 0; }
            .station { background: #111; color: yellow; padding: 8px; border: 1px solid #0f0; border-radius: 6px; min-height: 75px; display: flex; flex-direction: column; justify-content: space-between; }
            .station-title { color: yellow; font-size: 12px; font-weight: bold; margin-bottom: 5px; text-align: left; line-height: 1.2; word-break: break-word; }
            .controls-group { display: flex; justify-content: space-between; gap: 5px; }
            .list-button { flex-grow: 1; font-size: 12px; padding: 5px; text-decoration: none; border: 1px solid lime; border-radius: 4px; cursor: pointer; font-weight: bold; background: #003300; color: #fff; }
            .vid-button { font-size: 12px; padding: 5px 8px; text-decoration: none; border: 1px solid yellow; border-radius: 4px; cursor: pointer; font-weight: bold; background: #332200; color: yellow; }
            #player { position: fixed; bottom: 0; left: 0; width: 100%; background: #111; border-top: 2px solid lime; padding: 6px 0; z-index: 1000; }
            video { width: 90%; max-height: 105px; background: #000; }
            .info { font-size: 11px; color: #0f0; margin: 3px 0; }
            .player-controls { display: flex; justify-content: center; align-items: center; gap: 8px; margin: 3px 0; }
            .player-controls button { background: #222; color: #fff; border: 1px solid lime; padding: 4px 8px; font-family: monospace; font-size: 12px; border-radius: 3px; cursor: pointer; }
            .player-controls button.recording { background: #990000; border-color: #ff4444; color: yellow; font-weight: bold; }
        </style>
    </head>
    <body>
        <h2>Web &amp; Radio Player</h2>

        <div class="search-box">
            <input type="text" id="searchInput" placeholder="Search station..." oninput="filterStations()">
        </div>

        <div class="tab-nav">
            <button id="btn-air" class="tab-btn active" onclick="switchTab('air')">AIR ({{ categories.air|length }})</button>
            <button id="btn-tv" class="tab-btn" onclick="switchTab('tv')">TV Streams ({{ categories.tv|length }})</button>
            <button id="btn-others" class="tab-btn" onclick="switchTab('others')">Others ({{ categories.others|length }})</button>
        </div>

        {% for tab_key, label in [('air', 'Random AIR Station'), ('tv', 'Random TV Stream'), ('others', 'Random Other Station')] %}
        <div id="tab-{{ tab_key }}" class="tab-pane {% if tab_key == 'air' %}active{% endif %}">
            <div class="random-bar">
                <button class="random-btn" onclick="playRandom('{{ tab_key }}')">{{ label }} [0]</button>
                <button class="mode-btn" id="modeBtn-{{ tab_key }}" onclick="toggleNokiaMode()">Nokia Vid: OFF</button>
            </div>
            <div class="station-grid">
                {% for id, item in categories[tab_key].items() %}
                    <div class="station" data-title="{{ item.title }}">
                        <div class="station-title">{{ loop.index }}. {{ item.title }}</div>
                        <div class="controls-group">
                            <a href="javascript:void(0)" onclick="play('{{ id }}', false)" class="list-button">Play</a>
                            {% if tab_key == 'others' %}
                                <a href="javascript:void(0)" onclick="play('{{ id }}', true)" class="vid-button">Vid</a>
                            {% endif %}
                        </div>
                    </div>
                {% endfor %}
            </div>
        </div>
        {% endfor %}

        <div id="player" style="display:none;">
            <div class="info" id="nowPlaying"></div>
            <video id="media" controls autoplay playsinline></video>
            <div class="player-controls">
                <button onclick="toggleRecord()" id="recordButton">Rec [*]</button>
                <button onclick="copyUrl()" id="playerCopyButton">Copy</button>
            </div>
            <div class="info">0=Random | *=Rec | 2=Prev 5=Pause 8=Next #=Back</div>
        </div>

        <script>
            const allStations = {{ all_stations|tojson }};
            const stationsByCategory = {
                air: allStations.filter(s => s.category === 'air'),
                tv: allStations.filter(s => s.category === 'tv'),
                others: allStations.filter(s => s.category === 'others')
            };
            let activeTab = 'air';
            let current = -1;
            let nokiaVidMode = false;
            let currentForceVideo = false;
            const media = document.getElementById("media");
            const player = document.getElementById("player");
            const now = document.getElementById("nowPlaying");
            const playerCopyBtn = document.getElementById("playerCopyButton");
            const recordBtn = document.getElementById("recordButton");
            let activeRecId = null;

            function getPlaybackUrl(st, forceVideo) {
                if (forceVideo || (nokiaVidMode && st.category === 'others')) {
                    return "stream-vid/" + encodeURIComponent(st.id);
                }
                return st.is_hls ? st.url : ("stream/" + encodeURIComponent(st.id));
            }

            function toggleNokiaMode() {
                nokiaVidMode = !nokiaVidMode;
                document.querySelectorAll('.mode-btn').forEach(btn => {
                    btn.textContent = nokiaVidMode ? "Nokia Vid: ON" : "Nokia Vid: OFF";
                    btn.classList.toggle("active", nokiaVidMode);
                });
                if (current !== -1) {
                    play(allStations[current].id, nokiaVidMode && allStations[current].category === 'others');
                }
            }

            function switchTab(tabKey) {
                activeTab = tabKey;
                document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
                document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
                const btn = document.getElementById('btn-' + tabKey);
                const pane = document.getElementById('tab-' + tabKey);
                if (btn && pane) {
                    btn.classList.add('active');
                    pane.classList.add('active');
                    filterStations();
                }
            }

            function filterStations() {
                const q = document.getElementById('searchInput').value.toLowerCase().trim();
                const activePane = document.querySelector('.tab-pane.active');
                if (!activePane) return;
                activePane.querySelectorAll('.station').forEach(card => {
                    const title = card.getAttribute('data-title') || card.innerText;
                    card.style.display = title.toLowerCase().includes(q) ? 'flex' : 'none';
                });
            }

            function play(id, forceVideo = false) {
                if (activeRecId) stopRecording();
                current = allStations.findIndex(s => s.id === id);
                if (current === -1) return;
                const st = allStations[current];
                currentForceVideo = !!forceVideo || (nokiaVidMode && st.category === 'others');
                media.src = getPlaybackUrl(st, currentForceVideo);
                media.play().catch(() => {});
                const tag = currentForceVideo ? "[VID] " : (st.is_hls ? "[HLS] " : "[MP3] ");
                now.textContent = tag + st.title.toUpperCase();
                player.style.display = "block";
                playerCopyBtn.textContent = "Copy";
            }

            function playRandom(catKey) {
                const pool = stationsByCategory[catKey || activeTab || 'air'] || [];
                if (!pool.length) return;
                let idx = Math.floor(Math.random() * pool.length);
                if (pool.length > 1 && current !== -1 && pool[idx].id === allStations[current].id) {
                    idx = (idx + 1) % pool.length;
                }
                const st = pool[idx];
                play(st.id, nokiaVidMode && st.category === 'others');
            }

            function stepStation(delta) {
                if (!allStations.length) return;
                current = current === -1 ? 0 : (current + delta + allStations.length) % allStations.length;
                const st = allStations[current];
                play(st.id, nokiaVidMode && st.category === 'others');
            }

            function toggleRecord() {
                if (current === -1) return;
                activeRecId ? stopRecording() : startRecording();
            }

            function startRecording() {
                if (current === -1 || activeRecId) return;
                const st = allStations[current];
                const xhr = new XMLHttpRequest();
                xhr.open("GET", "record/start/" + encodeURIComponent(st.id), true);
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
                xhr.open("GET", "record/stop/" + encodeURIComponent(recId), true);
                xhr.onload = function () {
                    if (xhr.status === 200) {
                        const data = JSON.parse(xhr.responseText);
                        if (data.download_url) window.location.href = data.download_url;
                    }
                };
                xhr.send();
            }

            function copyUrl() {
                if (current === -1) return;
                const fullUrl = new URL(getPlaybackUrl(allStations[current], currentForceVideo), window.location.origin).href;
                if (navigator.clipboard) navigator.clipboard.writeText(fullUrl).catch(() => {});
                playerCopyBtn.textContent = "Copied";
            }

            document.addEventListener("keydown", function (e) {
                if (document.activeElement && document.activeElement.tagName === "INPUT") return;
                if (e.key === "0") playRandom(activeTab);
                else if (e.key === "*") toggleRecord();
                else if (e.key === "2") stepStation(-1);
                else if (e.key === "8") stepStation(1);
                else if (e.key === "5") media.paused ? media.play().catch(() => {}) : media.pause();
                else if (e.key === "#") player.style.display = "none";
            });
        </script>
    </body>
    </html>
    """
    return render_template_string(html, categories=categories_snapshot, all_stations=all_stations)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), debug=False)
