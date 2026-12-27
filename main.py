import json
import os
import re
import subprocess
import threading
import time
import urllib.request
import uuid
from flask import Flask, Response, jsonify, render_template_string, send_from_directory, url_for

app = Flask(__name__)

RECORDINGS_DIR = "/tmp/radio_recordings"
os.makedirs(RECORDINGS_DIR, exist_ok=True)

MAX_RECORD_BYTES = 50 * 1024 * 1024
MAX_FILE_AGE_SECONDS = 3600 * 2
MAX_STREAMS = int(os.environ.get("MAX_CONCURRENT_STREAMS", "6"))
stream_semaphore = threading.BoundedSemaphore(MAX_STREAMS)

GITHUB_JSON_URLS = [
    "https://raw.githubusercontent.com/codito/akashvani/master/stations.json",
    "https://raw.githubusercontent.com/codito/akashvani/main/stations.json",
]

STATIONS = []
STATION_MAP = {}
sync_lock = threading.Lock()
recordings_lock = threading.Lock()
active_recordings = {}


def make_slug(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (name or "").strip()).strip("_").lower()
    return slug or "air_station"


def is_hls(url: str) -> bool:
    return ".m3u8" in (url or "").lower()


def cleanup_recordings():
    now = time.time()
    try:
        for fn in os.listdir(RECORDINGS_DIR):
            fp = os.path.join(RECORDINGS_DIR, fn)
            if os.path.isfile(fp) and now - os.path.getmtime(fp) > MAX_FILE_AGE_SECONDS:
                try:
                    os.remove(fp)
                except OSError:
                    pass
    except OSError:
        pass


def fetch_stations():
    for url in GITHUB_JSON_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (AIR Player)"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                if resp.status != 200:
                    continue
                data = json.loads(resp.read().decode("utf-8"))
                raw = []
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            title = (item.get("channel_name") or item.get("name") or item.get("title") or "").strip()
                            stream = (item.get("stream_url") or item.get("url") or item.get("stream") or "").strip()
                            state = (item.get("state") or item.get("region") or "").strip()
                            if title and stream:
                                raw.append((title, stream, state))
                elif isinstance(data, dict):
                    for k, v in data.items():
                        if isinstance(v, str) and v.strip():
                            raw.append((k.strip(), v.strip(), ""))
                        elif isinstance(v, dict):
                            title = (v.get("channel_name") or v.get("name") or k).strip()
                            stream = (v.get("stream_url") or v.get("url") or v.get("stream") or "").strip()
                            state = (v.get("state") or v.get("region") or "").strip()
                            if title and stream:
                                raw.append((title, stream, state))
                if raw:
                    return raw
        except Exception as exc:
            print(f"Station sync failed ({url}): {exc}")
    return []


def sync_stations():
    with sync_lock:
        raw = fetch_stations()
        if not raw:
            return
        seen = {}
        new_list = []
        new_map = {}
        for title, url, state in raw:
            base = make_slug(title)
            n = seen.get(base, 0) + 1
            seen[base] = n
            sid = base if n == 1 else f"{base}_{n}"
            item = {"id": sid, "title": title, "url": url, "state": state, "hls": is_hls(url)}
            new_list.append(item)
            new_map[sid] = item
        STATIONS[:] = new_list
        STATION_MAP.clear()
        STATION_MAP.update(new_map)
        print(f"Loaded {len(new_list)} All India Radio stations.")


def bg_worker(interval_hours=12):
    cleanup_recordings()
    sync_stations()
    while True:
        time.sleep(interval_hours * 3600)
        cleanup_recordings()
        sync_stations()


threading.Thread(target=bg_worker, daemon=True).start()


def ffmpeg_mp3_chunks(url: str, stop_event: threading.Event):
    cmd = [
        "ffmpeg",
        "-loglevel", "error",
        "-reconnect", "1",
        "-reconnect_streamed", "1",
        "-reconnect_delay_max", "5",
        "-i", url,
        "-vn", "-ac", "1", "-b:a", "64k", "-f", "mp3", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=16384)
    try:
        while not stop_event.is_set():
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


@app.route("/health")
def health():
    return jsonify({"status": "ok", "stations": len(STATIONS)})


@app.route("/refresh")
def refresh():
    threading.Thread(target=sync_stations, daemon=True).start()
    return jsonify({"status": "refreshing", "stations": len(STATIONS)})


@app.route("/stream/<station_id>")
def stream_audio(station_id):
    st = STATION_MAP.get(station_id)
    if not st:
        return "Not found", 404
    if not stream_semaphore.acquire(timeout=3):
        return "Busy", 503

    stop_event = threading.Event()

    def generate():
        try:
            for chunk in ffmpeg_mp3_chunks(st["url"], stop_event):
                yield chunk
        finally:
            stop_event.set()
            stream_semaphore.release()

    return Response(
        generate(),
        mimetype="audio/mpeg",
        headers={"Cache-Control": "no-cache, no-store", "Accept-Ranges": "none"},
    )


@app.route("/record/start/<station_id>")
def record_start(station_id):
    st = STATION_MAP.get(station_id)
    if not st:
        return jsonify({"error": "Not found"}), 404
    cleanup_recordings()
    rec_id = uuid.uuid4().hex[:8]
    fname = f"{make_slug(st['title'])}_{time.strftime('%Y%m%d_%H%M%S')}_{rec_id}.mp3"
    fpath = os.path.join(RECORDINGS_DIR, fname)
    stop_event = threading.Event()
    state = {"id": rec_id, "filename": fname, "filepath": fpath, "bytes": 0, "stop": stop_event, "done": False}

    def writer():
        try:
            with open(fpath, "wb") as f:
                for chunk in ffmpeg_mp3_chunks(st["url"], stop_event):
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
    return jsonify({"rec_id": rec_id, "filename": fname})


@app.route("/record/stop/<rec_id>")
def record_stop(rec_id):
    with recordings_lock:
        state = active_recordings.get(rec_id)
    if not state:
        return jsonify({"error": "Not found"}), 404
    state["stop"].set()
    for _ in range(30):
        if state["done"]:
            break
        time.sleep(0.1)
    return jsonify({
        "rec_id": rec_id,
        "bytes": os.path.getsize(state["filepath"]) if os.path.exists(state["filepath"]) else 0,
        "download_url": url_for("download_recording", filename=state["filename"]),
    })


@app.route("/download/<filename>")
def download_recording(filename):
    return send_from_directory(RECORDINGS_DIR, os.path.basename(filename), as_attachment=True)


@app.route("/")
def index():
    with sync_lock:
        stations = list(STATIONS)
    states = sorted({s["state"] for s in stations if s["state"]})
    html = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>AIR 1.8</title>
  <style>
    body{background:#000;color:#0f0;font-family:monospace;margin:0;padding:3px;padding-bottom:92px;font-size:11px;text-align:center}
    .hdr{color:#ff0;font-weight:bold;margin:2px 0}
    input,select{background:#111;color:#ff0;border:1px solid #0f0;font-family:monospace;font-size:10px;padding:2px;max-width:86px}
    button{background:#111;color:#0f0;border:1px solid #0f0;font-family:monospace;font-size:10px;padding:2px 5px;margin:1px}
    .rec{background:#800;color:#ff0;border-color:#f44}
    .box{border:1px solid #0f0;background:#111;padding:6px;margin:4px auto;max-width:172px}
    .title{color:#ff0;font-weight:bold;word-break:break-word}
    .sub{color:#0c0;font-size:9px;margin:2px 0}
    #bar{position:fixed;bottom:0;left:0;right:0;background:#111;border-top:1px solid #0f0;padding:3px;display:none}
    audio{width:96%;height:26px}
    .now{font-size:9px;color:#ff0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  </style>
</head>
<body>
  <div class="hdr">AIR <span id="cnt">0/{{ stations|length }}</span></div>
  <div>
    <input id="q" placeholder="Find" oninput="applyFilter()">
    <select id="st" onchange="applyFilter()">
      <option value="">All</option>
      {% for s in states %}<option value="{{ s }}">{{ s }}</option>{% endfor %}
    </select>
  </div>
  <div>
    <button onclick="step(-1)">2:&lt;</button>
    <button onclick="playCur()">5:Play</button>
    <button onclick="step(1)">8:&gt;</button>
    <button onclick="randSt()">0:Rnd</button>
    <button onclick="resetFilter()">Clr</button>
  </div>
  <div class="box" onclick="playCur()">
    <div class="title" id="title">Loading...</div>
    <div class="sub" id="sub">-</div>
  </div>
  <div id="bar">
    <div class="now" id="now"></div>
    <audio id="aud" controls autoplay></audio>
    <div>
      <button id="recBtn" onclick="toggleRec()">*Rec</button>
      <button onclick="hideBar()">#Hide</button>
    </div>
  </div>
  <script>
    var ALL={{ stations|tojson }}, FLT=ALL.slice(), idx=0, cur=null, recId=null;
    var aud=document.getElementById("aud"), bar=document.getElementById("bar");
    function render(){
      var cnt=document.getElementById("cnt");
      if(!FLT.length){cnt.textContent="0/"+ALL.length;title.textContent="No match";sub.textContent="";return;}
      idx=(idx+FLT.length)%FLT.length;
      var s=FLT[idx];
      cnt.textContent=(idx+1)+"/"+FLT.length;
      document.getElementById("title").textContent=s.title;
      document.getElementById("sub").textContent=(s.state||"AIR")+(s.hls?" [HLS]":" [MP3]");
    }
    function playSt(s){
      if(!s)return;
      if(recId)stopRec();
      cur=s;
      aud.src=s.hls?s.url:("/stream/"+encodeURIComponent(s.id));
      aud.load();
      try{var p=aud.play();if(p&&p.catch)p.catch(function(){});}catch(e){}
      document.getElementById("now").textContent=s.title;
      bar.style.display="block";
    }
    function playCur(){if(FLT.length)playSt(FLT[idx]);}
    function step(d){if(!FLT.length)return;idx=(idx+d+FLT.length)%FLT.length;render();if(cur)playSt(FLT[idx]);}
    function randSt(){if(!FLT.length)return;idx=Math.floor(Math.random()*FLT.length);render();playSt(FLT[idx]);}
    function applyFilter(){
      var q=(document.getElementById("q").value||"").toLowerCase().trim();
      var st=document.getElementById("st").value;
      FLT=ALL.filter(function(s){return(!q||s.title.toLowerCase().indexOf(q)!==-1||s.state.toLowerCase().indexOf(q)!==-1)&&(!st||s.state===st);});
      idx=0;render();
    }
    function resetFilter(){document.getElementById("q").value="";document.getElementById("st").value="";applyFilter();}
    function hideBar(){bar.style.display="none";}
    function toggleRec(){if(cur)(recId?stopRec():startRec());}
    function startRec(){
      var x=new XMLHttpRequest();
      x.open("GET","/record/start/"+encodeURIComponent(cur.id),true);
      x.onload=function(){if(x.status===200){recId=JSON.parse(x.responseText).rec_id;var b=document.getElementById("recBtn");b.textContent="*Stop";b.className="rec";}};
      x.send();
    }
    function stopRec(){
      var id=recId;recId=null;
      var b=document.getElementById("recBtn");b.textContent="*Rec";b.className="";
      var x=new XMLHttpRequest();
      x.open("GET","/record/stop/"+encodeURIComponent(id),true);
      x.onload=function(){if(x.status===200){var d=JSON.parse(x.responseText);if(d.download_url)location.href=d.download_url;}};
      x.send();
    }
    document.addEventListener("keydown",function(e){
      var t=document.activeElement?document.activeElement.tagName:"";
      if(t==="INPUT"||t==="SELECT")return;
      if(e.key==="2"||e.key==="ArrowLeft")step(-1);
      else if(e.key==="8"||e.key==="ArrowRight")step(1);
      else if(e.key==="5")aud.paused?aud.play():aud.pause();
      else if(e.key==="0")randSt();
      else if(e.key==="*")toggleRec();
      else if(e.key==="#")hideBar();
    });
    render();
  </script>
</body>
</html>"""
    return render_template_string(html, stations=stations, states=states)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), debug=False)
