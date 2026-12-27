import hashlib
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
sync_lock = threading.Lock()

ICON_COLORS = [
    "#1b5e20", "#0d47a1", "#4a148c", "#b71c1c", "#e65100",
    "#004d40", "#33691e", "#880e4f", "#3e2723", "#1a237e",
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


def make_slug(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (name or "").strip()).strip("_").lower()
    return slug or "air_station"


def is_hls_url(url: str) -> bool:
    return ".m3u8" in (url or "").lower()


def infer_state(name: str, raw_state: str = "") -> str:
    if raw_state and raw_state.strip():
        return raw_state.strip()
    low = (name or "").lower()
    for state, keywords in STATE_KEYWORDS.items():
        if any(kw in low for kw in keywords):
            return state
    return "National / Other"


def make_badge(title: str) -> str:
    cleaned = re.sub(r"\b(air|akashvani|all india radio|fm|radio)\b", "", title, flags=re.IGNORECASE).strip()
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", cleaned or title) if w]
    if not words:
        return "AIR"
    if len(words) == 1:
        return words[0][:3].upper()
    return (words[0][0] + words[1][0]).upper()


def make_color(key: str) -> str:
    digest = hashlib.md5((key or "air").encode("utf-8")).hexdigest()
    return ICON_COLORS[int(digest[:4], 16) % len(ICON_COLORS)]


def fetch_raw_air_stations():
    for url in GITHUB_JSON_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (AIR Nokia Player)"})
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
                            state = infer_state(title, str(item.get("state") or item.get("region") or ""))
                            if title and stream and not is_hls_url(stream):
                                raw.append((title, stream, state))
                elif isinstance(data, dict):
                    for k, v in data.items():
                        if isinstance(v, str) and v.strip() and not is_hls_url(v):
                            title = k.strip()
                            raw.append((title, v.strip(), infer_state(title)))
                        elif isinstance(v, dict):
                            title = (v.get("channel_name") or v.get("name") or k).strip()
                            stream = (v.get("stream_url") or v.get("url") or v.get("stream") or "").strip()
                            state = infer_state(title, str(v.get("state") or v.get("region") or ""))
                            if title and stream and not is_hls_url(stream):
                                raw.append((title, stream, state))
                if raw:
                    return raw
        except Exception as exc:
            print(f"Station sync failed ({url}): {exc}")
    return []


def sync_stations():
    with sync_lock:
        raw = fetch_raw_air_stations()
        if not raw:
            return
        seen = {}
        new_list = []
        for title, url, state in raw:
            base = make_slug(title)
            n = seen.get(base, 0) + 1
            seen[base] = n
            sid = base if n == 1 else f"{base}_{n}"
            new_list.append({
                "id": sid,
                "title": title,
                "url": url,
                "state": state,
                "badge": make_badge(title),
                "color": make_color(state + title),
            })
        STATIONS[:] = new_list
        print(f"Loaded {len(new_list)} raw AIR stations.")


def bg_worker(interval_hours=12):
    sync_stations()
    while True:
        time.sleep(interval_hours * 3600)
        sync_stations()


threading.Thread(target=bg_worker, daemon=True).start()


@app.route("/health")
def health():
    return jsonify({"status": "ok", "stations": len(STATIONS)})


@app.route("/refresh")
def refresh():
    threading.Thread(target=sync_stations, daemon=True).start()
    return jsonify({"status": "refreshing", "stations": len(STATIONS)})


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
  <title>AIR Raw 106</title>
  <style>
    body{background:#000;color:#0f0;font-family:monospace;margin:0;padding:2px;font-size:11px;text-align:center}
    table{width:100%;border-collapse:collapse}
    td{padding:2px;vertical-align:middle}
    .hdr{background:#020;color:#ff0;font-weight:bold;border-bottom:1px solid #0f0;padding:2px}
    input,select{width:96%;background:#111;color:#ff0;border:1px solid #0f0;font-family:monospace;font-size:10px;padding:2px}
    button{background:#111;color:#0f0;border:1px solid #0f0;font-family:monospace;font-size:10px;font-weight:bold;padding:3px 5px;margin:1px}
    .arw{width:22px;height:78px;background:#111;color:#ff0;border:1px solid #0f0;font-size:13px;font-weight:bold}
    .card{border:1px solid #0f0;background:#111;padding:4px}
    .card-live{border:1px solid #ff0;background:#022;padding:4px}
    .badge{display:inline-block;padding:2px 6px;border:1px solid #ff0;color:#fff;font-size:10px;font-weight:bold;margin-bottom:2px}
    .title{color:#ff0;font-size:11px;font-weight:bold;word-break:break-word}
    .sub{color:#0d0;font-size:9px;margin-top:2px}
    .pill{display:inline-block;margin-top:3px;padding:1px 6px;background:#030;color:#fff;border:1px solid #0f0;font-size:9px}
    .pbox{margin-top:4px;border-top:1px solid #0f0;background:#111;padding:3px}
    #now{font-size:9px;color:#ff0;word-break:break-word}
    audio{width:98%;height:26px;margin-top:2px}
    .keys{font-size:8px;color:#0a0;margin-top:2px}
  </style>
</head>
<body>
  <div class="hdr">RAW AIR <span id="cnt">0/{{ stations|length }}</span></div>

  <table>
    <tr>
      <td style="width:50%"><input id="q" placeholder="Find" onkeyup="applyFilter()"></td>
      <td style="width:50%">
        <select id="st" onchange="applyFilter()">
          <option value="">State</option>
          {% for s in states %}<option value="{{ s }}">{{ s }}</option>{% endfor %}
        </select>
      </td>
    </tr>
  </table>

  <div>
    <button onclick="randSt()">0:Rnd</button>
    <button onclick="resetFilter()">#:Clr</button>
  </div>

  <table>
    <tr>
      <td style="width:24px"><button class="arw" onclick="step(-1)">&lt;</button></td>
      <td class="card" id="card" onclick="playCur()">
        <div class="badge" id="badge" style="background:#1b5e20">AIR</div>
        <div class="title" id="title">Loading...</div>
        <div class="sub" id="sub">-</div>
        <div class="pill" id="pill">PLAY</div>
      </td>
      <td style="width:24px"><button class="arw" onclick="step(1)">&gt;</button></td>
    </tr>
  </table>

  <div class="pbox">
    <div id="now">Press 5 or PLAY</div>
    <audio id="media" controls playsinline></audio>
    <div>
      <button onclick="step(-1)">2:&lt;</button>
      <button onclick="togglePlay()">5:P/P</button>
      <button onclick="step(1)">8:&gt;</button>
    </div>
    <div class="keys">2/8=Chg 5=P/P 0=Rnd #=Clr</div>
  </div>

  <script>
    var ALL={{ stations|tojson }}, FLT=ALL.slice(), idx=0, cur=null;
    var media=document.getElementById("media");

    function render(){
      var cnt=document.getElementById("cnt"), card=document.getElementById("card");
      if(!FLT.length){
        cnt.textContent="0/"+ALL.length;
        document.getElementById("badge").textContent="-";
        document.getElementById("title").textContent="No match";
        document.getElementById("sub").textContent="Press # to clear";
        document.getElementById("pill").textContent="-";
        card.className="card";
        return;
      }
      idx=(idx+FLT.length)%FLT.length;
      var s=FLT[idx];
      cnt.textContent=(idx+1)+"/"+FLT.length;
      var b=document.getElementById("badge");
      b.textContent=s.badge||"AIR";
      b.style.background=s.color||"#1b5e20";
      document.getElementById("title").textContent=s.title;
      document.getElementById("sub").textContent=s.state||"AIR";
      var isLive=cur&&cur.id===s.id;
      card.className=isLive?"card-live":"card";
      document.getElementById("pill").textContent=isLive?"LIVE":"PLAY";
    }

    function playSt(s){
      if(!s)return;
      cur=s;
      media.src=s.url;
      media.load();
      try{var p=media.play();if(p&&p.catch)p.catch(function(){});}catch(e){}
      document.getElementById("now").textContent=s.title;
      render();
    }

    function playCur(){if(FLT.length)playSt(FLT[idx]);}
    function togglePlay(){
      if(!cur){playCur();return;}
      if(media.paused)media.play();else media.pause();
    }
    function step(d){
      if(!FLT.length)return;
      idx=(idx+d+FLT.length)%FLT.length;
      render();
      if(cur)playSt(FLT[idx]);
    }
    function randSt(){
      if(!FLT.length)return;
      idx=Math.floor(Math.random()*FLT.length);
      render();
      playSt(FLT[idx]);
    }
    function applyFilter(){
      var q=(document.getElementById("q").value||"").toLowerCase().trim();
      var st=document.getElementById("st").value;
      FLT=ALL.filter(function(s){
        return(!q||s.title.toLowerCase().indexOf(q)!==-1||s.state.toLowerCase().indexOf(q)!==-1)&&(!st||s.state===st);
      });
      idx=0;
      render();
    }
    function resetFilter(){
      document.getElementById("q").value="";
      document.getElementById("st").value="";
      applyFilter();
    }
    document.addEventListener("keydown",function(e){
      var t=document.activeElement?document.activeElement.tagName:"";
      if(t==="INPUT"||t==="SELECT")return;
      if(e.key==="2"||e.key==="ArrowLeft")step(-1);
      else if(e.key==="8"||e.key==="ArrowRight")step(1);
      else if(e.key==="5")togglePlay();
      else if(e.key==="0")randSt();
      else if(e.key==="#")resetFilter();
    });
    render();
  </script>
</body>
</html>"""
    return render_template_string(html, stations=stations, states=states)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), debug=False)
