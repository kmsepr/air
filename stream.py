import json
import os
import re
import threading
import time
import urllib.request
from flask import Flask, jsonify, render_template_string

app = Flask(__name__)

CACHE_FILE = "/tmp/akashvani_cache.json"
SYNC_COOLDOWN = 15

GITHUB_JSON_URLS = [
    "https://raw.githubusercontent.com/codito/akashvani/master/stations.json",
    "https://raw.githubusercontent.com/codito/akashvani/main/stations.json",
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

STATIONS = []
sync_lock = threading.Lock()
last_attempt = 0.0
last_error = ""


def infer_state(title: str, raw_state: str = "") -> str:
    if raw_state and raw_state.strip():
        return raw_state.strip()
    low = (title or "").lower()
    for state, kws in STATE_KEYWORDS.items():
        if any(k in low for k in kws):
            return state
    return "Other"


def parse_items(data) -> list:
    out = []
    if isinstance(data, list):
        for row in data:
            if isinstance(row, dict):
                title = (row.get("channel_name") or row.get("name") or row.get("title") or "").strip()
                url = (row.get("stream_url") or row.get("url") or row.get("stream") or "").strip()
                state = infer_state(title, str(row.get("state") or row.get("region") or ""))
                if title and url:
                    out.append({"title": title, "url": url, "state": state})
    elif isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, str) and v.strip():
                title = str(k).strip()
                out.append({"title": title, "url": v.strip(), "state": infer_state(title)})
            elif isinstance(v, dict):
                title = (v.get("channel_name") or v.get("name") or str(k)).strip()
                url = (v.get("stream_url") or v.get("url") or v.get("stream") or "").strip()
                state = infer_state(title, str(v.get("state") or v.get("region") or ""))
                if title and url:
                    out.append({"title": title, "url": url, "state": state})
    return out


def save_cache(items: list):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f)
    except OSError:
        pass


def load_cache() -> list:
    try:
        if os.path.isfile(CACHE_FILE):
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
    except Exception:
        pass
    return []


def fetch_stations() -> list:
    global last_error
    errs = []
    for url in GITHUB_JSON_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status != 200:
                    errs.append(f"HTTP {resp.status}")
                    continue
                items = parse_items(json.loads(resp.read().decode("utf-8")))
                if items:
                    last_error = ""
                    return items
                errs.append("empty json")
        except Exception as exc:
            errs.append(str(exc))
    last_error = " | ".join(errs)
    return []


def sync_stations(force: bool = False):
    global last_attempt
    now = time.time()
    with sync_lock:
        if not force and STATIONS and (now - last_attempt) < SYNC_COOLDOWN:
            return
        last_attempt = now

    items = fetch_stations()
    if items:
        save_cache(items)
        with sync_lock:
            STATIONS[:] = items
        return

    cached = load_cache()
    if cached:
        with sync_lock:
            if not STATIONS:
                STATIONS[:] = cached


with sync_lock:
    init_cache = load_cache()
    if init_cache:
        STATIONS[:] = init_cache


def bg_loop():
    sync_stations(force=True)
    while True:
        time.sleep(12 * 3600)
        sync_stations(force=True)


threading.Thread(target=bg_loop, daemon=True).start()


@app.route("/health")
def health():
    with sync_lock:
        count = len(STATIONS)
    return jsonify({"status": "ok", "stations": count, "error": last_error})


@app.route("/")
def index():
    with sync_lock:
        empty = len(STATIONS) == 0
    if empty:
        sync_stations(force=False)
    with sync_lock:
        stations = list(STATIONS)
    states = sorted({s["state"] for s in stations if s.get("state")})

    html = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>AIR</title>
  <style>
    body{background:#000;color:#0f0;font-family:monospace;margin:0;padding:3px;text-align:center}
    .wrap{max-width:220px;margin:0 auto}
    .top{font-size:12px;color:#ff0;font-weight:bold;padding:2px 0}
    select,button{font-family:monospace;font-size:11px;font-weight:bold;border:1px solid #0f0;background:#111;color:#ff0}
    select{width:100%;padding:3px;margin:3px 0}
    .row{margin:3px 0}
    button{padding:4px 7px;margin:1px}
    .box{border:1px solid #0f0;background:#111;padding:6px;margin:4px 0}
    .name{color:#ff0;font-size:12px;font-weight:bold;word-break:break-word}
    .st{color:#0d0;font-size:10px;margin-top:2px}
    audio{width:100%;height:28px;margin-top:4px}
    .hint{color:#090;font-size:9px;margin-top:3px}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">AIR <span id="cnt">0/{{ stations|length }}</span></div>
    <select id="stateSel" onchange="setState()">
      <option value="">All States</option>
      {% for st in states %}<option value="{{ st }}">{{ st }}</option>{% endfor %}
    </select>
    <div class="row">
      <button onclick="step(-1)">2:&lt;</button>
      <button onclick="togglePlay()">5:Play</button>
      <button onclick="step(1)">8:&gt;</button>
      <button onclick="randomSt()">0:Rnd</button>
    </div>
    <div class="box" onclick="playCur()">
      <div class="name" id="name">Loading...</div>
      <div class="st" id="st">-</div>
    </div>
    <audio id="aud" controls playsinline></audio>
    <div class="hint">2/8 Chg  5 Play  0 Rnd</div>
  </div>
  <script>
    var ALL={{ stations|tojson }}, LIST=ALL.slice(), i=0;
    var aud=document.getElementById("aud");
    function show(){
      var cnt=document.getElementById("cnt");
      if(!LIST.length){
        cnt.textContent="0/"+ALL.length;
        document.getElementById("name").textContent="No stations";
        document.getElementById("st").textContent="";
        return;
      }
      i=(i+LIST.length)%LIST.length;
      var s=LIST[i];
      cnt.textContent=(i+1)+"/"+LIST.length;
      document.getElementById("name").textContent=s.title;
      document.getElementById("st").textContent=s.state||"";
    }
    function playCur(){
      if(!LIST.length)return;
      show();
      aud.src=LIST[i].url;
      aud.load();
      try{var p=aud.play();if(p&&p.catch)p.catch(function(){});}catch(e){}
    }
    function togglePlay(){
      if(!aud.src){playCur();return;}
      if(aud.paused)aud.play();else aud.pause();
    }
    function step(d){
      if(!LIST.length)return;
      i=(i+d+LIST.length)%LIST.length;
      playCur();
    }
    function randomSt(){
      if(!LIST.length)return;
      i=Math.floor(Math.random()*LIST.length);
      playCur();
    }
    function setState(){
      var v=document.getElementById("stateSel").value;
      LIST=v?ALL.filter(function(s){return s.state===v;}):ALL.slice();
      i=0;
      show();
    }
    document.addEventListener("keydown",function(e){
      if(document.activeElement&&document.activeElement.tagName==="SELECT")return;
      if(e.key==="2"||e.key==="ArrowLeft")step(-1);
      else if(e.key==="8"||e.key==="ArrowRight")step(1);
      else if(e.key==="5")togglePlay();
      else if(e.key==="0")randomSt();
    });
    show();
  </script>
</body>
</html>"""
    return render_template_string(html, stations=stations, states=states)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), debug=False)
