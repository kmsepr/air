import json
import os
import re
import threading
import time
import urllib.request
from flask import Flask, jsonify, render_template_string

app = Flask(__name__)

GITHUB_JSON_URLS = [
    "https://raw.githubusercontent.com/codito/akashvani/master/stations.json",
    "https://raw.githubusercontent.com/codito/akashvani/main/stations.json",
]

STATIONS = []
stations_lock = threading.Lock()


def fetch_air_stations():
    for url in GITHUB_JSON_URLS:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Simple AIR Player)"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status != 200:
                    continue
                data = json.loads(resp.read().decode("utf-8"))
                out = []
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            name = (item.get("channel_name") or item.get("name") or item.get("title") or "").strip()
                            stream = (item.get("stream_url") or item.get("url") or item.get("stream") or "").strip()
                            if name and stream:
                                out.append({
                                    "id": re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower(),
                                    "title": name,
                                    "url": stream,
                                })
                elif isinstance(data, dict):
                    for k, v in data.items():
                        if isinstance(v, str) and v.strip():
                            out.append({
                                "id": re.sub(r"[^a-zA-Z0-9]+", "_", k).strip("_").lower(),
                                "title": k.strip(),
                                "url": v.strip(),
                            })
                        elif isinstance(v, dict):
                            name = (v.get("channel_name") or v.get("name") or k).strip()
                            stream = (v.get("stream_url") or v.get("url") or v.get("stream") or "").strip()
                            if name and stream:
                                out.append({
                                    "id": re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower(),
                                    "title": name,
                                    "url": stream,
                                })
                if out:
                    return out
        except Exception as err:
            print(f"AIR fetch error ({url}): {err}")
    return []


def sync_loop(interval_hours=12):
    while True:
        found = fetch_air_stations()
        if found:
            with stations_lock:
                STATIONS.clear()
                STATIONS.extend(found)
            print(f"Loaded {len(found)} All India Radio stations.")
        time.sleep(interval_hours * 3600)


threading.Thread(target=sync_loop, daemon=True).start()


@app.route("/health")
def health():
    with stations_lock:
        count = len(STATIONS)
    return jsonify({"status": "ok", "stations": count})


@app.route("/")
def index():
    with stations_lock:
        stations = list(STATIONS)

    html = """<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AIR Player</title>
    <style>
        body { background: #000; color: #0f0; font-family: monospace; text-align: center; margin: 0; padding: 4px; padding-bottom: 112px; font-size: 11px; }
        h2 { font-size: 13px; margin: 4px 0; color: #ff0; }
        input { width: 94%; max-width: 320px; padding: 5px; background: #111; color: #ff0; border: 1px solid #0f0; font-family: monospace; font-size: 11px; margin-bottom: 4px; }
        .bar { margin-bottom: 6px; }
        button { background: #111; color: #ff0; border: 1px solid #0f0; padding: 4px 8px; font-family: monospace; font-size: 11px; font-weight: bold; margin: 2px; cursor: pointer; }
        .list { max-width: 420px; margin: 0 auto; text-align: left; }
        .item { display: block; padding: 6px 7px; margin: 3px 0; background: #111; color: #ff0; border: 1px solid #0f0; text-decoration: none; font-size: 11px; word-break: break-word; }
        .item.active { background: #030; border-color: #ff0; color: #fff; }
        #player { position: fixed; bottom: 0; left: 0; width: 100%; background: #111; border-top: 2px solid #0f0; padding: 4px 0; }
        video { width: 94%; max-height: 62px; background: #000; }
        .now { font-size: 10px; color: #0f0; margin: 2px 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding: 0 6px; }
    </style>
</head>
<body>
    <h2>AIR ({{ stations|length }})</h2>
    <input type="text" id="q" placeholder="Search AIR..." onkeyup="filterList()">
    <div class="bar">
        <button onclick="playRandom()">0:Rand</button>
        <button onclick="step(-1)">2:Prev</button>
        <button onclick="step(1)">8:Next</button>
    </div>

    <div class="list" id="list">
        {% for s in stations %}
        <a href="javascript:void(0)" class="item" data-title="{{ s.title|lower }}" onclick="playIdx({{ loop.index0 }})">
            {{ loop.index }}. {{ s.title }}
        </a>
        {% else %}
        <p>Loading stations... refresh in a few seconds.</p>
        {% endfor %}
    </div>

    <div id="player">
        <div class="now" id="now">Tap a station to play</div>
        <video id="media" controls playsinline></video>
    </div>

    <script>
        var stations = {{ stations|tojson }};
        var current = -1;
        var media = document.getElementById("media");
        var now = document.getElementById("now");

        function playIdx(i) {
            if (!stations.length) return;
            current = (i + stations.length) % stations.length;
            var st = stations[current];
            media.src = st.url;
            media.load();
            try { var p = media.play(); if (p && p.catch) p.catch(function(){}); } catch (e) {}
            now.textContent = st.title;
            var items = document.querySelectorAll(".item");
            for (var k = 0; k < items.length; k++) {
                items[k].className = (k === current) ? "item active" : "item";
            }
        }

        function step(delta) {
            if (!stations.length) return;
            playIdx(current === -1 ? 0 : current + delta);
        }

        function playRandom() {
            if (!stations.length) return;
            playIdx(Math.floor(Math.random() * stations.length));
        }

        function filterList() {
            var q = (document.getElementById("q").value || "").toLowerCase();
            var items = document.querySelectorAll(".item");
            for (var k = 0; k < items.length; k++) {
                var t = items[k].getAttribute("data-title") || "";
                items[k].style.display = t.indexOf(q) !== -1 ? "block" : "none";
            }
        }

        document.addEventListener("keydown", function (e) {
            if (document.activeElement && document.activeElement.tagName === "INPUT") return;
            if (e.key === "0") playRandom();
            else if (e.key === "2" || e.key === "ArrowLeft") step(-1);
            else if (e.key === "8" || e.key === "ArrowRight") step(1);
            else if (e.key === "5") media.paused ? media.play() : media.pause();
        });
    </script>
</body>
</html>"""
    return render_template_string(html, stations=stations)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), debug=False)
