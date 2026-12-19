"""
RoofDrip AI - Smart rooftop drip irrigation app (3D look, analytics, free Groq AI)
Run:  streamlit run app.py
"""
import os, time, random, json
import numpy as np
import pandas as pd
import requests
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="RoofDrip AI", page_icon="💧", layout="wide")

# ------------------------------------------------------------------ GROQ FREE API KEY (private, not shown on the web page)
# Option 1 (easiest): paste your free key between the quotes below.
GROQ_API_KEY = ""
# Option 2: Streamlit secrets or an environment variable named GROQ_API_KEY also work.
if not GROQ_API_KEY:
    try:
        GROQ_API_KEY = st.secrets.get("GROQ_API_KEY", "")
    except Exception:
        GROQ_API_KEY = ""
api_key = GROQ_API_KEY or os.getenv("GROQ_API_KEY", "")
model = "llama-3.3-70b-versatile"   # free Groq model (fixed, not shown on the page)

# ------------------------------------------------------------------ 3D LOOK (CSS)
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@400;600;800&display=swap');
html, body, [class*="css"] {font-family:'Bricolage Grotesque',sans-serif;}
.stApp {background: radial-gradient(1200px 600px at 20% -10%, #17414a 0%, #08161a 55%, #050d10 100%); color:#e8f4f2;}
header[data-testid="stHeader"] {background:transparent;}
section[data-testid="stSidebar"] {background:#0b1f24; border-right:1px solid #1d4650;}
.scene {perspective:900px;}
.card {background:linear-gradient(145deg,rgba(63,208,224,.16),rgba(18,50,58,.55));
  border:1px solid rgba(63,208,224,.35); border-radius:18px; padding:16px 18px;
  transform:rotateX(6deg) rotateY(-6deg); transform-style:preserve-3d;
  box-shadow:14px 18px 30px rgba(0,0,0,.45), inset 0 1px 0 rgba(255,255,255,.18);
  transition:transform .35s ease, box-shadow .35s ease;}
.card:hover {transform:rotateX(0) rotateY(0) translateZ(14px) scale(1.03);
  box-shadow:0 26px 40px rgba(63,208,224,.25);}
.card .v {font-size:2.1rem; font-weight:800; transform:translateZ(30px); line-height:1.1;}
.card .l {font-size:.9rem; opacity:.8; transform:translateZ(14px);}
.hero {font-size:2.6rem; font-weight:800; letter-spacing:-1px;
  text-shadow:1px 1px 0 #1d4650,2px 2px 0 #1a3f48,3px 3px 0 #163740,4px 4px 12px rgba(0,0,0,.6);}
.sub {opacity:.75; margin-bottom:10px;}
.stTabs [data-baseweb="tab"] {font-weight:600;}
@media (prefers-reduced-motion: reduce){.card,.card:hover{transition:none;transform:none;}}
</style>
""", unsafe_allow_html=True)

def card(label, value, color="#e8f4f2"):
    return (f'<div class="scene"><div class="card"><div class="l">{label}</div>'
            f'<div class="v" style="color:{color}">{value}</div></div></div>')

# ------------------------------------------------------------------ CROP DATABASE
# thresholds = soil moisture % below which we should irrigate; kc = crop water factor
CROPS = {
    "Tomato":   {"low": 55, "kc": 1.05},
    "Chilli":   {"low": 50, "kc": 0.90},
    "Spinach":  {"low": 60, "kc": 0.95},
    "Okra":     {"low": 45, "kc": 1.00},
    "Brinjal":  {"low": 55, "kc": 1.00},
    "Cucumber": {"low": 60, "kc": 1.00},
    "Mint":     {"low": 65, "kc": 1.00},
}

# ------------------------------------------------------------------ SIDEBAR
with st.sidebar:
    st.markdown("## 💧 RoofDrip AI")
    st.caption("Smart rooftop drip irrigation")
    st.divider()
    place = st.text_input("Village / city", "Rawalpindi")
    lat = st.number_input("Latitude", value=33.60, format="%.4f")
    lon = st.number_input("Longitude", value=73.05, format="%.4f")
    n_beds = st.slider("Number of beds", 2, 8, 4)
    bed_area = st.number_input("Area per bed (m²)", 0.5, 20.0, 2.0, 0.5)
    tank_l = st.number_input("Water tank size (litres)", 50, 5000, 500, 50)
    liters_hr = st.number_input("Drip flow per bed (L/hour)", 2.0, 100.0, 12.0, 1.0)
    st.divider()
    live = st.toggle("Live sensor mode (ESP32)", False,
                     help="Off = built-in demo sensors. On = read your device URL.")
    device_url = st.text_input("ESP32 URL", "http://192.168.1.50/data") if live else ""

crop_names = []
with st.sidebar:
    st.markdown("**Crop in each bed**")
    for i in range(n_beds):
        crop_names.append(st.selectbox(f"Bed {i+1}", list(CROPS), index=i % len(CROPS), key=f"crop{i}"))

# ------------------------------------------------------------------ STATE
if "beds" not in st.session_state or len(st.session_state.beds) != n_beds:
    rng = random.Random(7)
    st.session_state.beds = [{"moist": rng.uniform(35, 75), "valve": False, "litres": 0.0} for _ in range(n_beds)]
    st.session_state.tank = float(tank_l)
    st.session_state.log = []
    t = pd.date_range(end=pd.Timestamp.now().floor("h"), periods=48, freq="h")
    base = np.array([b["moist"] for b in st.session_state.beds])
    hist = {}
    for i in range(n_beds):
        wave = base[i] + 12 * np.sin(np.linspace(0, 6, 48) + i) - np.linspace(0, 8, 48)
        hist[f"Bed {i+1}"] = np.clip(wave + np.random.normal(0, 1.5, 48), 15, 95)
    st.session_state.hist = pd.DataFrame(hist, index=t)
    st.session_state.iot = [{"temp": 30 + random.uniform(-2, 2), "ec": random.uniform(.8, 1.8),
                             "ph": random.uniform(6.0, 7.2), "battery": random.uniform(60, 100),
                             "rssi": random.randint(-80, -50), "flow": 0.0, "seen": time.time()}
                            for _ in range(n_beds)]

S = st.session_state
S.setdefault("mqtt", {"log": [], "sent": 0, "dropped": 0})
S.setdefault("faults", {})

# ---- Virtual MQTT cloud (simulated broker for demo and testing, no internet needed)
def mqtt_publish(topic, payload, qos=0, direction="device → cloud"):
    m, loss = S.mqtt, st.session_state.get("loss_pct", 5) / 100
    m["sent"] += 1
    lost = random.random() < loss
    if lost and qos >= 1:                      # QoS 1 retries once
        lost = random.random() < loss
    if lost: m["dropped"] += 1
    m["log"].insert(0, {"time": time.strftime("%H:%M:%S"), "dir": direction, "topic": topic, "QoS": qos,
                        "status": "dropped" if lost else "delivered", "ms": random.randint(40, 350),
                        "payload": json.dumps(payload)})
    del m["log"][150:]
    return not lost

def cloud_publish():
    farm, qos = st.session_state.get("farm_id", "farm1"), st.session_state.get("qos", 0)
    for i, b in enumerate(S.beds):
        if S.faults.get(i, {}).get("offline"): continue
        v = S.iot[i]
        ok = mqtt_publish(f"roofdrip/{farm}/bed{i+1}/telemetry",
                          {"moisture": round(b["moist"], 1), "temp": round(v["temp"], 1), "ec": round(v["ec"], 2),
                           "ph": round(v["ph"], 1), "battery": round(v["battery"]), "rssi": v["rssi"],
                           "valve": int(b["valve"])}, qos)
        if ok: v["seen"] = time.time()

def apply_faults():
    for i, f in list(S.faults.items()):
        if i >= n_beds: continue
        b, v = S.beds[i], S.iot[i]
        if f.get("offline"): v["seen"] = time.time() - 7200
        if f.get("lowbat"): v["battery"] = 12.0
        if f.get("salt"): v["ec"] = max(v["ec"], 3.1)
        if "stuck" in f: b["moist"] = f["stuck"]
        if f.pop("leak", False): b["moist"] = max(10, b["moist"] - 20)
        if f.get("clog") and b["valve"]: b["moist"] = max(10, b["moist"] - 4.0)

def tick():
    """Simulate (or read) one time step of sensors."""
    if live and device_url:
        try:
            data = requests.get(device_url, timeout=4).json()   # expects {"moisture":[..]}
            for i, m in enumerate(data["moisture"][:n_beds]):
                S.beds[i]["moist"] = float(m)
                for key in ("temp", "ec", "ph", "battery", "rssi", "flow"):
                    if key in data and i < len(data[key]):
                        S.iot[i][key] = float(data[key][i])
                S.iot[i]["seen"] = time.time()
            S.hist.loc[S.hist.index[-1] + pd.Timedelta(hours=1)] = {f"Bed {i+1}": b["moist"] for i, b in enumerate(S.beds)}
            return
        except Exception as e:
            st.sidebar.error(f"Device not reachable: {e}")
    for i, b in enumerate(S.beds):
        if b["valve"] and S.tank > 0:
            used = liters_hr / 6          # 10-minute step
            b["moist"] = min(95, b["moist"] + 4.0)
            b["litres"] += used
            S.tank -= used
        else:
            b["moist"] = max(10, b["moist"] - random.uniform(0.4, 1.6))
    for i, b in enumerate(S.beds):
        v = S.iot[i]
        v["temp"] = float(np.clip(v["temp"] + random.uniform(-.6, .6), 20, 45))
        v["ec"] = float(np.clip(v["ec"] + random.uniform(-.03, .08) * (0.5 if b["valve"] else 1), .3, 4))
        v["ph"] = float(np.clip(v["ph"] + random.uniform(-.05, .05), 4.5, 8.5))
        v["battery"] = max(0, v["battery"] - .05)
        v["rssi"] = int(np.clip(v["rssi"] + random.randint(-2, 2), -95, -40))
        v["flow"] = liters_hr if b["valve"] and S.tank > 0 else 0.0
    apply_faults()
    cloud_publish()
    row = {f"Bed {i+1}": b["moist"] for i, b in enumerate(S.beds)}
    S.hist.loc[S.hist.index[-1] + pd.Timedelta(hours=1)] = row

def send_valve(i, on):
    """Send an open/close command to the real ESP32 (live mode only)."""
    try:
        base = device_url.rsplit("/", 1)[0]
        requests.get(f"{base}/valve", params={"bed": i, "on": int(on)}, timeout=4)
    except Exception as e:
        st.sidebar.error(f"Valve command failed: {e}")

@st.cache_data(ttl=1800, show_spinner=False)
def get_weather(lat, lon):
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
           "&current=temperature_2m,relative_humidity_2m"
           "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,"
           "precipitation_probability_max,et0_fao_evapotranspiration"
           "&timezone=auto&forecast_days=7" % (lat, lon))
    try:
        return requests.get(url, timeout=8).json()
    except Exception:
        return None

w = get_weather(lat, lon)
if w and "daily" in w:
    d = pd.DataFrame(w["daily"]).rename(columns={"time": "Date"})
    temp_now = w["current"]["temperature_2m"]; hum_now = w["current"]["relative_humidity_2m"]
else:  # offline fallback
    d = pd.DataFrame({"Date": pd.date_range(pd.Timestamp.today(), periods=7).strftime("%Y-%m-%d"),
                      "temperature_2m_max": [34] * 7, "temperature_2m_min": [24] * 7,
                      "precipitation_sum": [0] * 7, "precipitation_probability_max": [10] * 7,
                      "et0_fao_evapotranspiration": [5.5] * 7})
    temp_now, hum_now = 32, 45

# ------------------------------------------------------------------ AI LOGIC
def plan():
    """Rule-based smart plan: moisture + rain forecast + crop need."""
    rain_p = d["precipitation_probability_max"].iloc[0]
    rain_mm = d["precipitation_sum"].iloc[0]
    et0 = d["et0_fao_evapotranspiration"].iloc[0]
    rows = []
    for i, b in enumerate(S.beds):
        c = CROPS[crop_names[i]]
        need_mm = max(0.0, et0 * c["kc"])                    # 1 mm on 1 m² = 1 litre
        litres = need_mm * bed_area / 0.9                    # 90% drip efficiency
        if rain_p >= 70 and rain_mm >= 3:
            act, why = "Skip", "Rain expected today"
        elif b["moist"] < c["low"]:
            act, why = "Irrigate now", f"Soil {b['moist']:.0f}% is below {c['low']}%"
        elif b["moist"] < c["low"] + 10:
            act, why = "Irrigate evening", "Getting close to dry"
        else:
            act, why = "Wait", "Soil moisture is fine"
        mins = litres / liters_hr * 60 if act.startswith("Irrigate") else 0
        rows.append({"Bed": f"Bed {i+1}", "Crop": crop_names[i], "Soil %": round(b["moist"]),
                     "Action": act, "Why": why, "Water (L)": round(litres if mins else 0, 1),
                     "Run (min)": round(mins)})
    return pd.DataFrame(rows)

def ask_ai(question, context):
    if not api_key:
        return "The AI advisor is temporarily unavailable. Please try again later."
    try:
        from groq import Groq
        client = Groq(api_key=api_key)
        r = client.chat.completions.create(
            model=model, temperature=0.4, max_tokens=700,
            messages=[
                {"role": "system", "content":
                 "You are an expert in smart farming and drip irrigation for rooftop vegetable gardens "
                 "in rural areas. Give short, practical, simple advice a non-technical farmer understands. "
                 "Use litres, minutes and local low-cost tips. Use the live data given."},
                {"role": "user", "content": f"LIVE DATA:\n{context}\n\nQUESTION: {question}"}])
        return r.choices[0].message.content
    except Exception as e:
        return f"AI error: {e}"

def context_text():
    p = plan()
    return (f"Place: {place}. Now: {temp_now}°C, humidity {hum_now}%. Tank: {S.tank:.0f}/{tank_l} L.\n"
            f"Forecast today: rain chance {d['precipitation_probability_max'].iloc[0]}%, "
            f"ET0 {d['et0_fao_evapotranspiration'].iloc[0]} mm.\nBeds:\n" + p.to_string(index=False))

# ------------------------------------------------------------------ 3D ROOFTOP
def cuboid(x, y, z, dx, dy, dz, color, name, op=1.0):
    X = [x, x+dx, x+dx, x, x, x+dx, x+dx, x]
    Y = [y, y, y+dy, y+dy, y, y, y+dy, y+dy]
    Z = [z, z, z, z, z+dz, z+dz, z+dz, z+dz]
    I = [7, 0, 0, 0, 4, 4, 6, 6, 4, 0, 3, 2]
    J = [3, 4, 1, 2, 5, 6, 5, 2, 0, 1, 6, 3]
    K = [0, 7, 2, 3, 6, 7, 1, 1, 5, 5, 7, 6]
    return go.Mesh3d(x=X, y=Y, z=Z, i=I, j=J, k=K, color=color, opacity=op, name=name,
                     flatshading=True, hovertemplate=name + "<extra></extra>",
                     lighting=dict(ambient=.55, diffuse=.9, specular=.4, roughness=.5))

def moisture_color(m):
    return "#ff6b6b" if m < 35 else "#ffc857" if m < 50 else "#9be564" if m < 75 else "#3fd0e0"

def rooftop_3d():
    fig = go.Figure()
    cols = 2 if n_beds <= 4 else 4
    rows = int(np.ceil(n_beds / cols))
    W = cols * 3.2 + 1; H = rows * 3.2 + 1
    fig.add_trace(cuboid(0, 0, -0.4, W, H, 0.4, "#2b3b40", "Roof slab"))
    fig.add_trace(cuboid(W + 0.3, 0.3, -0.4, 1.0, 1.0, 2.2, "#3a7bd5", f"Tank {S.tank:.0f} L", .55))
    lvl = max(0.05, 2.0 * S.tank / tank_l)
    fig.add_trace(cuboid(W + 0.35, 0.35, -0.35, .9, .9, lvl, "#3fd0e0", "Water level", .9))
    for i, b in enumerate(S.beds):
        r, c = divmod(i, cols)
        x, y = 0.5 + c * 3.2, 0.5 + r * 3.2
        fig.add_trace(cuboid(x, y, 0, 2.7, 2.7, .45, "#6b4a2f", f"Bed {i+1} soil"))
        fig.add_trace(cuboid(x + .1, y + .1, .45, 2.5, 2.5, .05 + b["moist"] / 100 * .5,
                             moisture_color(b["moist"]), f"Bed {i+1}: {crop_names[i]} {b['moist']:.0f}%", .85))
        for k in range(3):                       # drip lines + plants
            yy = y + .5 + k * .85
            fig.add_trace(go.Scatter3d(x=[x + .1, x + 2.6], y=[yy, yy], z=[.55, .55], mode="lines",
                          line=dict(color="#3fd0e0" if b["valve"] else "#5b7077", width=6), showlegend=False,
                          hoverinfo="skip"))
            px = np.linspace(x + .5, x + 2.2, 4)
            fig.add_trace(go.Scatter3d(x=px, y=[yy] * 4, z=[.9] * 4, mode="markers",
                          marker=dict(size=9, color="#4caf50", symbol="diamond"), showlegend=False,
                          hoverinfo="skip"))
        fig.add_trace(go.Scatter3d(x=[x + 1.35], y=[y + 1.35], z=[1.7], mode="text",
                      text=[f"Bed {i+1} · {b['moist']:.0f}%"], textfont=dict(color="white", size=13),
                      showlegend=False, hoverinfo="skip"))
    ax = dict(visible=False)
    fig.update_layout(height=520, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
                      scene=dict(xaxis=ax, yaxis=ax, zaxis=ax, aspectmode="data",
                                 camera=dict(eye=dict(x=1.5, y=-1.7, z=1.2))), showlegend=False)
    return fig

def gauge(val, title, color):
    f = go.Figure(go.Indicator(mode="gauge+number", value=val, title={"text": title},
        gauge=dict(axis=dict(range=[0, 100]), bar=dict(color=color), bgcolor="#12323a",
                   borderwidth=0)))
    f.update_layout(height=190, margin=dict(l=20, r=20, t=40, b=0), paper_bgcolor="rgba(0,0,0,0)",
                    font=dict(color="#e8f4f2"))
    return f

# ------------------------------------------------------------------ HEADER
st.markdown('<div class="hero">RoofDrip AI</div>', unsafe_allow_html=True)
st.markdown(f'<div class="sub">Smart rooftop drip irrigation for {place}</div>', unsafe_allow_html=True)

c1, c2 = st.columns([1, 5])
if c1.button("⏱ Next 10 min"):
    tick()
auto = c2.toggle("Auto-irrigate (AI opens valves when soil is dry)", False)
if auto:
    p = plan()
    for i, row in p.iterrows():
        S.beds[i]["valve"] = row["Action"] == "Irrigate now"
    tick()

avg = np.mean([b["moist"] for b in S.beds])
used = sum(b["litres"] for b in S.beds)
saved = used * 0.45 / 0.55 if used else 0     # drip vs. flood watering (~45% saving)
k = st.columns(5)
k[0].markdown(card("Avg soil moisture", f"{avg:.0f}%", moisture_color(avg)), unsafe_allow_html=True)
k[1].markdown(card("Tank water", f"{S.tank:.0f} L", "#3fd0e0"), unsafe_allow_html=True)
k[2].markdown(card("Temperature", f"{temp_now}°C", "#ffc857"), unsafe_allow_html=True)
k[3].markdown(card("Water used", f"{used:.1f} L"), unsafe_allow_html=True)
k[4].markdown(card("Saved vs hose", f"{saved:.1f} L", "#9be564"), unsafe_allow_html=True)
if S.tank < tank_l * 0.15:
    st.warning("Tank is almost empty. Please refill it.")

t1, t2, t3, t4, t6, t9, t10, t7, t8, t5 = st.tabs(["🏠 3D Rooftop", "📊 Analytics", "🌦 Weather & Plan", "🤖 AI Advisor",
    "📡 IoT Hub", "☁ Virtual MQTT", "⛈ Weather AI", "🔮 Predictions", "🧬 Crop Genomics", "🔧 Setup guide"])

with t1:
    left, right = st.columns([3, 1.2])
    left.plotly_chart(rooftop_3d(), width="stretch")
    with right:
        st.markdown("**Valves** (tap to water)")
        for i, b in enumerate(S.beds):
            new = st.toggle(f"Bed {i+1} · {crop_names[i]}", b["valve"], key=f"v{i}")
            if new != b["valve"] and live and device_url:
                send_valve(i, new)
            elif new != b["valve"]:            # virtual cloud: command out, device acknowledges
                tp = f"roofdrip/{st.session_state.get('farm_id', 'farm1')}/bed{i+1}"
                mqtt_publish(tp + "/cmd", {"valve": int(new)}, 1, "cloud → device")
                mqtt_publish(tp + "/ack", {"valve": int(new), "ok": True}, 1)
            b["valve"] = new
        st.caption("Colour: red dry · yellow low · green good · blue wet")
    gcols = st.columns(min(n_beds, 4))
    for i, b in enumerate(S.beds):
        gcols[i % len(gcols)].plotly_chart(gauge(b["moist"], f"Bed {i+1}", moisture_color(b["moist"])),
                                           width="stretch", key=f"g{i}")

with t2:
    h = S.hist
    fig = go.Figure()
    for col in h.columns:
        fig.add_trace(go.Scatter(x=h.index, y=h[col], mode="lines", name=col, line=dict(width=3)))
    fig.add_hline(y=50, line_dash="dot", line_color="#ffc857", annotation_text="Dry line")
    fig.update_layout(title="Soil moisture – last 48 hours", height=360, paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    st.plotly_chart(fig, width="stretch")
    a, b_ = st.columns(2)
    wb = pd.DataFrame({"Bed": [f"Bed {i+1}" for i in range(n_beds)], "Litres": [x["litres"] for x in S.beds]})
    f2 = go.Figure(go.Bar(x=wb["Bed"], y=wb["Litres"], marker_color="#3fd0e0"))
    f2.update_layout(title="Water used per bed", height=300, paper_bgcolor="rgba(0,0,0,0)",
                     plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    a.plotly_chart(f2, width="stretch")
    z = h.tail(24).T.values
    f3 = go.Figure(go.Surface(z=z, colorscale="Tealgrn"))
    f3.update_layout(title="3D moisture surface (beds × hours)", height=300, margin=dict(l=0, r=0, t=40, b=0),
                     paper_bgcolor="rgba(0,0,0,0)", font=dict(color="#e8f4f2"))
    b_.plotly_chart(f3, width="stretch")
    st.download_button("⬇ Download data (CSV)", h.to_csv().encode(), "roofdrip_data.csv")

with t3:
    st.subheader("7-day forecast")
    f4 = go.Figure()
    f4.add_trace(go.Bar(x=d["Date"], y=d["precipitation_sum"], name="Rain (mm)", marker_color="#3a7bd5"))
    f4.add_trace(go.Scatter(x=d["Date"], y=d["et0_fao_evapotranspiration"], name="Plant thirst ET₀ (mm)",
                            line=dict(color="#ffc857", width=4)))
    f4.add_trace(go.Scatter(x=d["Date"], y=d["temperature_2m_max"], name="Max °C",
                            line=dict(color="#ff6b6b", dash="dot")))
    f4.update_layout(height=320, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(18,50,58,.5)",
                     font=dict(color="#e8f4f2"))
    st.plotly_chart(f4, width="stretch")
    st.subheader("Today's irrigation plan")
    st.dataframe(plan(), width="stretch", hide_index=True)

with t4:
    st.caption("Ask anything. The AI sees your live beds, tank and weather.")
    quick = st.pills("Quick questions", ["Should I water now?", "Why are my leaves yellow?",
                     "How to save water?", "Weekly plan please"])
    q = st.chat_input("Type your question (English or Urdu)…") or quick
    if "chat" not in S: S.chat = []
    if q:
        with st.spinner("AI is thinking…"):
            S.chat.append(("user", q)); S.chat.append(("assistant", ask_ai(q, context_text())))
    for role, msg in S.chat:
        st.chat_message(role).write(msg)

with t5:
    st.markdown("""
**Hardware (low cost, ~PKR 6,000–10,000 per 4 beds)**
- ESP32 board, capacitive soil-moisture sensor per bed, relay module + 12 V solenoid valve per bed
- 12 V power (solar panel + battery works), drip tape, tank with filter, tank float sensor

**ESP32 must answer at your URL with JSON like:** `{"moisture":[48,62,55,40]}`
Turn on *Live sensor mode* in the sidebar and paste its address. Without hardware the app runs in demo mode.
""")


# ================================================================== IoT HUB
KY = {"Tomato": 1.05, "Chilli": 1.1, "Spinach": 1.0, "Okra": 1.15, "Brinjal": 1.05, "Cucumber": 1.1, "Mint": .9}
BASE_YIELD = {"Tomato": 8, "Chilli": 2.5, "Spinach": 3, "Okra": 2, "Brinjal": 6, "Cucumber": 6, "Mint": 3}  # kg/m² per season, typical

def alerts():
    out = []
    for i, b in enumerate(S.beds):
        n, v = f"Bed {i+1}", S.iot[i]
        col = S.hist[n].tail(6).values
        if time.time() - v["seen"] > 3600: out.append(("🔴", n, "Device offline for over 1 hour"))
        if v["battery"] < 20: out.append(("🟠", n, f"Battery low ({v['battery']:.0f}%)"))
        if v["rssi"] < -85: out.append(("🟠", n, f"Weak Wi-Fi signal ({v['rssi']:.0f} dBm)"))
        if v["ec"] > 2.5: out.append(("🟠", n, f"Salty soil, EC {v['ec']:.1f} mS/cm. Flush with fresh water"))
        if not 5.5 <= v["ph"] <= 7.5: out.append(("🟡", n, f"Soil pH {v['ph']:.1f} is outside 5.5 to 7.5"))
        if len(col) >= 6 and np.ptp(col) < 0.05: out.append(("🔴", n, "Sensor reading is stuck. Check the probe"))
        if len(col) >= 2 and col[-2] - col[-1] > 15: out.append(("🔴", n, "Sudden moisture drop. Possible leak or sensor fault"))
        if b["valve"] and v["flow"] > 0 and len(col) >= 2 and col[-1] - col[-2] < 0.5:
            out.append(("🟠", n, "Valve open but moisture not rising. Possible clogged emitter"))
    if S.tank < tank_l * .15: out.append(("🔴", "Tank", "Water below 15%. Refill soon"))
    return out

with t6:
    st.subheader("Connected devices")
    rows = []
    for i, b in enumerate(S.beds):
        v = S.iot[i]
        rows.append({"Device": f"ESP32-BED{i+1}", "Status": "🟢 online" if time.time() - v["seen"] < 3600 else "🔴 offline",
                     "Soil %": round(b["moist"]), "Temp °C": round(v["temp"], 1), "EC mS/cm": round(v["ec"], 2),
                     "pH": round(v["ph"], 1), "Battery %": round(v["battery"]), "Wi-Fi dBm": int(v["rssi"]),
                     "Valve": "OPEN" if b["valve"] else "closed", "Flow L/h": round(v["flow"], 1)})
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    al = alerts()
    st.subheader(f"Smart alerts ({len(al)})")
    if al:
        for ic, n, msg in al: st.write(f"{ic} **{n}**: {msg}")
    else:
        st.success("All devices and beds look healthy.")
    cA, cB = st.columns(2)
    names = [f"Bed {i+1}" for i in range(n_beds)]
    fe = go.Figure(go.Bar(x=names, y=[v["ec"] for v in S.iot], marker_color="#ffc857"))
    fe.add_hline(y=2.5, line_dash="dot", line_color="#ff6b6b", annotation_text="Salt danger")
    fe.update_layout(title="Soil salinity (EC)", height=280, paper_bgcolor="rgba(0,0,0,0)",
                     plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    cA.plotly_chart(fe, width="stretch")
    fb = go.Figure(go.Bar(x=names, y=[v["battery"] for v in S.iot], marker_color="#9be564"))
    fb.update_layout(title="Sensor battery %", height=280, paper_bgcolor="rgba(0,0,0,0)",
                     plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    cB.plotly_chart(fb, width="stretch")
    with st.expander("ESP32 starter code (reads soil sensors, opens valves)"):
        st.code('''#include <WiFi.h>
#include <WebServer.h>
const char* ssid = "YOUR_WIFI"; const char* pass = "YOUR_PASSWORD";
int soilPins[4] = {34, 35, 32, 33}, relayPins[4] = {26, 27, 14, 12};
WebServer server(80);
void sendData() {            // app reads this: {"moisture":[48,62,55,40]}
  String j = "{\\"moisture\\":[";
  for (int i = 0; i < 4; i++) {
    int pct = constrain(map(analogRead(soilPins[i]), 3200, 1300, 0, 100), 0, 100); // calibrate dry/wet
    j += String(pct) + (i < 3 ? "," : "");
  }
  server.send(200, "application/json", j + "]}");
}
void valve() {               // app calls /valve?bed=0&on=1
  int b = server.arg("bed").toInt();
  digitalWrite(relayPins[b], server.arg("on") == "1" ? LOW : HIGH);
  server.send(200, "text/plain", "ok");
}
void setup() {
  for (int i = 0; i < 4; i++) { pinMode(relayPins[i], OUTPUT); digitalWrite(relayPins[i], HIGH); }
  WiFi.begin(ssid, pass); while (WiFi.status() != WL_CONNECTED) delay(300);
  server.on("/data", sendData); server.on("/valve", valve); server.begin();
}
void loop() { server.handleClient(); }''', language="cpp")
        st.caption("Optional extra fields in the JSON: temp, ec, ph, battery, rssi, flow (one number per bed).")

# ================================================================== PREDICTIVE ANALYTICS
with t7:
    st.subheader("When will each bed need water?")
    fc, rows = {}, []
    for i in range(n_beds):
        n = f"Bed {i+1}"; cur = S.beds[i]["moist"]; low = CROPS[crop_names[i]]["low"]
        diffs = np.diff(S.hist[n].tail(24).values); neg = diffs[diffs < 0]
        slope = float(np.median(neg)) if len(neg) else -.5          # % lost per hour
        sigma = float(max(np.std(neg), .3)) if len(neg) > 2 else .5
        hrs = max(0.0, (cur - low) / -slope) if slope < 0 else 99
        fc[n] = (cur, slope, sigma, low)
        rows.append({"Bed": n, "Crop": crop_names[i], "Now %": round(cur), "Drying rate %/h": round(-slope, 2),
                     "Hours until water needed": round(hrs, 1),
                     "Water at": (pd.Timestamp.now() + pd.Timedelta(hours=hrs)).strftime("%a %I:%M %p")})
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    pick = st.selectbox("Show 24-hour forecast for", list(fc))
    cur, slope, sigma, low = fc[pick]; hh = np.arange(0, 25)
    mid = np.clip(cur + slope * hh, 0, 100); band = 1.5 * sigma * np.sqrt(hh)
    ff = go.Figure()
    ff.add_trace(go.Scatter(x=hh, y=np.clip(mid + band, 0, 100), line=dict(width=0), showlegend=False))
    ff.add_trace(go.Scatter(x=hh, y=np.clip(mid - band, 0, 100), fill="tonexty", line=dict(width=0),
                            fillcolor="rgba(63,208,224,.25)", name="Likely range"))
    ff.add_trace(go.Scatter(x=hh, y=mid, name="Forecast", line=dict(color="#3fd0e0", width=4)))
    ff.add_hline(y=low, line_dash="dot", line_color="#ffc857", annotation_text="Water below this")
    ff.update_layout(height=320, xaxis_title="Hours from now", yaxis_title="Soil moisture %",
                     paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    st.plotly_chart(ff, width="stretch")

    st.subheader("Will the tank last? (7-day water budget)")
    need = []
    for k_ in range(7):
        et, rain = d["et0_fao_evapotranspiration"].iloc[k_], d["precipitation_sum"].iloc[k_]
        need.append(sum(max(0, et * CROPS[c]["kc"] - .8 * rain) * bed_area / .9 for c in crop_names))
    left = S.tank - np.cumsum(need)
    ft = go.Figure(go.Scatter(x=d["Date"], y=np.clip(left, 0, None), fill="tozeroy", line=dict(color="#3fd0e0", width=4)))
    ft.update_layout(height=260, yaxis_title="Tank litres left", paper_bgcolor="rgba(0,0,0,0)",
                     plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    st.plotly_chart(ft, width="stretch")
    empty = next((k_ for k_, v_ in enumerate(left) if v_ <= 0), None)
    st.info(f"Expected use: about {np.mean(need):.0f} L per day. " +
            (f"Tank runs empty around **{d['Date'].iloc[empty]}**. Plan a refill before then." if empty is not None
             else "Tank should last the full 7 days."))

    st.subheader("Yield outlook (FAO water-stress model)")
    yr = []
    for i in range(n_beds):
        c = crop_names[i]; avg_m = S.hist[f"Bed {i+1}"].tail(48).mean()
        ratio = float(np.clip(avg_m / (CROPS[c]["low"] + 10), 0, 1))
        pot = BASE_YIELD[c] * bed_area; est = pot * max(0, 1 - KY[c] * (1 - ratio))
        yr.append({"Bed": f"Bed {i+1}", "Crop": c, "Potential kg": round(pot, 1), "Expected kg": round(est, 1),
                   "Loss from dry soil %": round(100 * (1 - est / pot), 1)})
    yd = pd.DataFrame(yr)
    fy = go.Figure([go.Bar(x=yd["Bed"], y=yd["Potential kg"], name="Potential", marker_color="#5b7077"),
                    go.Bar(x=yd["Bed"], y=yd["Expected kg"], name="Expected now", marker_color="#9be564")])
    fy.update_layout(barmode="group", height=280, paper_bgcolor="rgba(0,0,0,0)",
                     plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    st.plotly_chart(fy, width="stretch")
    st.dataframe(yd, width="stretch", hide_index=True)
    st.caption("Estimates use typical seasonal yields and the FAO-33 water-stress formula. They are guides, not guarantees.")
    if st.button("🤖 Ask AI to explain these predictions"):
        with st.spinner("AI is thinking…"):
            st.write(ask_ai("Explain these predictions simply and give 3 actions for this week.",
                            context_text() + "\n\nPredictions:\n" + pd.DataFrame(rows).to_string(index=False)
                            + "\n\nYield:\n" + yd.to_string(index=False)))

# ================================================================== CROP GENOMICS
MARKERS = {   # marker: (what it does, {trait: weight})
    "DREB2A": ("Drought and heat master switch", {"drought": 3, "heat": 2}),
    "NCED":   ("Makes ABA hormone, closes leaf pores to save water", {"drought": 3}),
    "P5CS":   ("Makes proline, protects cells from drying and salt", {"drought": 2, "salt": 2}),
    "ERECTA": ("Leaf pore density, better water-use efficiency", {"drought": 2}),
    "HSFA1":  ("Heat-shock regulator, protects proteins in heat", {"heat": 3}),
    "SOS1":   ("Pumps sodium out of roots", {"salt": 3}),
    "HKT1":   ("Keeps sodium out of leaves", {"salt": 2}),
}
ARCH = {   # allele dosage 0, 1 or 2 favourable copies
    "Local landrace (drought-adapted)": {"DREB2A": 2, "NCED": 2, "P5CS": 1, "ERECTA": 1, "HSFA1": 1, "SOS1": 0, "HKT1": 1},
    "High-yield hybrid":               {"DREB2A": 0, "NCED": 1, "P5CS": 0, "ERECTA": 0, "HSFA1": 1, "SOS1": 0, "HKT1": 0},
    "Heat-tolerant line":              {"DREB2A": 1, "NCED": 0, "P5CS": 1, "ERECTA": 1, "HSFA1": 2, "SOS1": 0, "HKT1": 0},
    "Salt-tolerant line":              {"DREB2A": 0, "NCED": 1, "P5CS": 2, "ERECTA": 0, "HSFA1": 0, "SOS1": 2, "HKT1": 2},
}
TRAITS = ["drought", "heat", "salt"]

def trait_scores(g):
    out = {}
    for t in TRAITS:
        num = sum(w[t] * g.get(m, 0) / 2 for m, (_, w) in MARKERS.items() if t in w)
        den = sum(w[t] for _, (_, w) in MARKERS.items() if t in w)
        out[t] = 100 * num / den
    return out

def env_stress(i):
    low = CROPS[crop_names[i]]["low"] + 10
    return {"drought": float(np.clip((low - S.beds[i]["moist"]) / low, 0, 1)),
            "heat": float(np.clip((d["temperature_2m_max"].iloc[0] - 32) / 10, 0, 1)),
            "salt": float(np.clip((S.iot[i]["ec"] - 1.5) / 2, 0, 1))}

def ge_risk(sc, env):
    p = 1.0
    for t in TRAITS: p *= 1 - env[t] * (1 - sc[t] / 100)
    return 100 * (1 - p)

with t8:
    st.subheader("Crop genetics meets live field conditions")
    st.caption("Match each bed's plant genotype (its gene markers) with today's drought, heat and salt stress "
               "to see risk and the best variety to plant.")
    lines = dict(ARCH)
    up = st.file_uploader("Optional: upload your seed's marker data (CSV with columns marker,dosage)", type="csv")
    if up is not None:
        try:
            u = pd.read_csv(up); lines["My uploaded line"] = {str(r.marker): int(r.dosage) for r in u.itertuples()}
        except Exception as e:
            st.error(f"Could not read the CSV: {e}")
    st.download_button("⬇ CSV template", "marker,dosage\n" + "\n".join(f"{m},1" for m in MARKERS), "genotype_template.csv")
    gcol = st.columns(min(n_beds, 4)); chosen = []
    for i in range(n_beds):
        chosen.append(gcol[i % len(gcol)].selectbox(f"Bed {i+1} ({crop_names[i]}) genotype", list(lines), key=f"geno{i}"))
    summ = []
    for i in range(n_beds):
        env = env_stress(i); sc = trait_scores(lines[chosen[i]]); r = ge_risk(sc, env)
        best = min(lines, key=lambda k_: ge_risk(trait_scores(lines[k_]), env))
        summ.append({"Bed": f"Bed {i+1}", "Genotype": chosen[i], "Drought tol.": round(sc["drought"]),
                     "Heat tol.": round(sc["heat"]), "Salt tol.": round(sc["salt"]),
                     "Stress risk %": round(r), "Best line for today": best,
                     "Risk with best %": round(ge_risk(trait_scores(lines[best]), env))})
    st.dataframe(pd.DataFrame(summ), width="stretch", hide_index=True)

    sel = st.selectbox("Inspect bed", range(n_beds), format_func=lambda i: f"Bed {i+1} · {crop_names[i]}")
    g = lines[chosen[sel]]; sc = trait_scores(g); env = env_stress(sel)
    L, R = st.columns(2)
    fr = go.Figure(go.Scatterpolar(r=[sc[t] for t in TRAITS] + [sc["drought"]],
                   theta=["Drought", "Heat", "Salt", "Drought"], fill="toself", line=dict(color="#9be564")))
    fr.add_trace(go.Scatterpolar(r=[100 * env[t] for t in TRAITS] + [100 * env["drought"]],
                 theta=["Drought", "Heat", "Salt", "Drought"], fill="toself", line=dict(color="#ff6b6b"), name="Field stress today"))
    fr.update_layout(title="Green: plant tolerance · Red: stress today", height=340, paper_bgcolor="rgba(0,0,0,0)",
                     font=dict(color="#e8f4f2"), polar=dict(radialaxis=dict(range=[0, 100])), showlegend=False)
    L.plotly_chart(fr, width="stretch")
    gene_rows = []
    for m, (what, w) in MARKERS.items():
        e = max(env[t] for t in w); dose = g.get(m, 0)
        state = ("▲ switched on, protecting" if dose > 0 else "⚠ no protection") if e > .3 else "idle, no stress"
        gene_rows.append({"Marker": m, "Job": what, "Copies": f"{dose}/2", "Right now": state})
    R.dataframe(pd.DataFrame(gene_rows), width="stretch", hide_index=True, height=300)
    if sc["drought"] >= 70 and .1 < env["drought"] < .5:
        advice = "Strong drought genes. You can try **deficit irrigation** and cut water by about 15%."
    elif sc["drought"] < 40 and env["drought"] > .3:
        advice = "Weak drought genes and the soil is dry. **Water earlier** and raise the dry-line by about 5%."
    else:
        advice = "Keep the normal irrigation plan for this genotype."
    st.success(advice)
    st.caption("The marker panel and line profiles are simplified educational references, not lab results. "
               "For real decisions, upload your seed supplier's or a genotyping lab's marker data as CSV "
               "(Pakistani options include NARC and NIGAB).")
    if st.button("🤖 Ask AI for genotype and variety advice"):
        with st.spinner("AI is thinking…"):
            st.write(ask_ai("Explain this genotype result simply. Suggest which variety to plant next season, "
                            "and any irrigation changes.",
                            context_text() + f"\n\nBed {sel+1} genotype: {chosen[sel]} scores {sc}, today's stress {env}.\n"
                            + pd.DataFrame(summ).to_string(index=False)))

# ================================================================== VIRTUAL MQTT LAB (demo / testing)
with t9:
    st.subheader("Virtual MQTT cloud (test mode)")
    st.caption("A simulated cloud broker. No internet, account or hardware needed. Virtual ESP32 devices publish "
               "sensor data to topics, the app subscribes, and valve commands travel back the same way.")
    q1, q2, q3 = st.columns(3)
    farm = q1.text_input("Farm ID", "farm1", key="farm_id")
    q2.slider("Packet loss %", 0, 60, 5, key="loss_pct")
    q3.selectbox("QoS (0 = send once, 1 = retry once)", [0, 1], key="qos")
    st.code(f"App subscribes:    roofdrip/{farm}/+/telemetry\nDevices subscribe: roofdrip/{farm}/+/cmd", language="text")

    mq = S.mqtt; lg = pd.DataFrame(mq["log"])
    ok_n = mq["sent"] - mq["dropped"]
    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(card("Messages sent", mq["sent"]), unsafe_allow_html=True)
    k2.markdown(card("Delivered", ok_n, "#9be564"), unsafe_allow_html=True)
    k3.markdown(card("Dropped", f"{100 * mq['dropped'] / max(1, mq['sent']):.0f}%", "#ff6b6b"), unsafe_allow_html=True)
    k4.markdown(card("Avg delay", f"{lg['ms'].mean():.0f} ms" if len(lg) else "–", "#ffc857"), unsafe_allow_html=True)

    b1, b2 = st.columns(2)
    if b1.button("▶ Run 6 steps (1 hour)"):
        for _ in range(6): tick()
        st.rerun()
    if b2.button("🧹 Clear message log"):
        S.mqtt = {"log": [], "sent": 0, "dropped": 0}; st.rerun()

    st.markdown("**Fault injection** (then press *Next 10 min* and open the IoT Hub tab to see the alert)")
    fa, fb, fc_ = st.columns([1, 2, 1])
    fbed = fa.selectbox("Bed", range(n_beds), format_func=lambda i: f"Bed {i+1}")
    FAULTS = {"Device goes offline": "offline", "Battery nearly dead": "lowbat", "Salty soil": "salt",
              "Stuck sensor": "stuck", "Pipe leak": "leak", "Clogged emitter (open the valve first)": "clog"}
    ftype = fb.selectbox("Fault", list(FAULTS))
    if fc_.button("💥 Inject fault"):
        key = FAULTS[ftype]
        S.faults.setdefault(fbed, {})[key] = S.beds[fbed]["moist"] if key == "stuck" else True
        st.toast(f"{ftype} injected on Bed {fbed+1}"); tick(); st.rerun()
    if S.faults:
        st.write("Active faults: " + ", ".join(f"Bed {i+1}: {', '.join(f)}" for i, f in S.faults.items() if f))
        if st.button("✅ Clear all faults"):
            S.faults.clear(); st.rerun()

    if len(lg):
        st.markdown("**Live message log** (valve switches in the 3D tab also appear here)")
        st.dataframe(lg.head(30)[["time", "dir", "topic", "QoS", "status", "ms", "payload"]],
                     width="stretch", hide_index=True)
        fl = go.Figure(go.Scatter(y=lg[lg.status == "delivered"]["ms"].iloc[::-1].values, mode="lines+markers",
                                  line=dict(color="#3fd0e0")))
        fl.update_layout(title="Delivery delay (ms)", height=240, paper_bgcolor="rgba(0,0,0,0)",
                         plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
        st.plotly_chart(fl, width="stretch")
    else:
        st.info("No messages yet. Press **Next 10 min** or **Run 6 steps** to start the virtual devices.")
    st.caption("Going real later: swap this simulator for the paho-mqtt library and a free broker such as HiveMQ Cloud. "
               "The topics and message format stay exactly the same.")

# ================================================================== WEATHER AI (ensemble forecast, what-if, risks)
HV = {"temp": "temperature_2m", "hum": "relative_humidity_2m", "rain": "precipitation",
      "wind": "wind_speed_10m", "et": "et0_fao_evapotranspiration"}

@st.cache_data(ttl=1800, show_spinner=False)
def hourly_ensemble(la, lo):
    """Averages 4 free weather models (best match, ECMWF, GFS, ICON). Their disagreement = uncertainty."""
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={la}&longitude={lo}&timezone=auto&forecast_days=3"
           "&hourly=" + ",".join(HV.values()) + "&models=best_match,ecmwf_ifs025,gfs_seamless,icon_seamless")
    try:
        h = pd.DataFrame(requests.get(url, timeout=10).json()["hourly"])
        out = pd.DataFrame({"time": pd.to_datetime(h["time"])})
        for k_, v_ in HV.items():
            cols = [c for c in h.columns if c.startswith(v_ + "_")] or ([v_] if v_ in h else [])
            out[k_] = h[cols].mean(axis=1)
            out[k_ + "_sd"] = h[cols].std(axis=1).fillna(0) if len(cols) > 1 else 0.0
        return out if len(out) >= 24 else None
    except Exception:
        return None

def demo_hourly():
    t = pd.date_range(pd.Timestamp.now().floor("h"), periods=72, freq="h"); x = np.arange(72); hr = t.hour.values
    rng = np.random.default_rng(3)
    df_ = pd.DataFrame({"time": t, "temp": 31 + 7 * np.sin((hr - 9) / 24 * 2 * np.pi) + rng.normal(0, .4, 72),
                        "hum": np.clip(55 - 20 * np.sin((hr - 9) / 24 * 2 * np.pi) + (x > 30) * 25, 20, 100),
                        "rain": np.where((x > 32) & (x < 37), 2.5, 0.0), "wind": 12 + 6 * np.sin(x / 6) + (x > 30) * 14,
                        "et": np.maximum(0, np.sin((hr - 6) / 12 * np.pi)) * .6})
    for c in HV: df_[c + "_sd"] = df_[c].abs() * .06 + .1
    return df_

@st.cache_data(ttl=3600, show_spinner=False)
def geocode(q):
    try:
        return requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": q, "count": 5},
                            timeout=8).json().get("results", [])
    except Exception:
        return []

with t10:
    st.subheader("Weather AI: 72-hour farm forecast")
    st.caption("Four free weather models are combined. When they disagree, the forecast is less certain, and you see that as a shaded band.")
    g1, g2 = st.columns([2, 1])
    q = g1.text_input("Search another place (optional)", "", placeholder="e.g. Murree, Faisalabad, Multan")
    wlat, wlon, wname = lat, lon, place
    if q:
        res = geocode(q)
        if res:
            ix = g1.selectbox("Pick the match", range(len(res)),
                              format_func=lambda i: f"{res[i]['name']}, {res[i].get('admin1', '')}, {res[i]['country']}")
            wlat, wlon, wname = res[ix]["latitude"], res[ix]["longitude"], res[ix]["name"]
        else:
            g1.warning("Place not found. Showing your farm location.")
    g2.map(pd.DataFrame({"lat": [wlat], "lon": [wlon]}), size=3000, height=150)

    wx = hourly_ensemble(round(wlat, 3), round(wlon, 3))
    if wx is None:
        wx = demo_hourly(); st.info("Live forecast is not reachable, so demo weather is shown.")
    w1, w2, w3, w4 = st.columns(4)
    horizon = w1.select_slider("Hours ahead", [24, 48, 72], 72)
    dT = w2.slider("What-if: temperature change °C", -5.0, 8.0, 0.0, .5)
    rx = w3.slider("What-if: rain multiplier", 0.0, 3.0, 1.0, .1)
    wlim = w4.slider("Wind alert km/h", 15, 60, 30)

    df = wx.head(horizon).copy()
    if df["et"].isna().all():                      # some models omit evaporation, so estimate from the day's ET
        shape = np.maximum(0, np.sin((df["time"].dt.hour - 6) / 12 * np.pi))
        df["et"] = shape * float(d["et0_fao_evapotranspiration"].iloc[0]) / 7.6
    df = df.fillna(0)
    df["temp"] += dT; df["rain"] = df["rain"].clip(lower=0) * rx; df["et"] = df["et"].clip(lower=0) * (1 + .04 * dT)
    conf = 100 * (1 - .5 * np.clip(df["temp_sd"].mean() / 3, 0, 1) - .5 * np.clip(df["rain_sd"].mean() / 1.5, 0, 1))
    c1, c2, c3, c4 = st.columns(4)
    c1.markdown(card("Hottest hour", f"{df['temp'].max():.0f}°C", "#ffc857"), unsafe_allow_html=True)
    c2.markdown(card("Total rain", f"{df['rain'].sum():.1f} mm", "#3fd0e0"), unsafe_allow_html=True)
    c3.markdown(card("Peak wind", f"{df['wind'].max():.0f} km/h"), unsafe_allow_html=True)
    c4.markdown(card("Forecast confidence", f"{conf:.0f}%", "#9be564" if conf >= 70 else "#ffc857"), unsafe_allow_html=True)

    metric = st.radio("Show", ["Temperature °C", "Rain mm", "Humidity %", "Wind km/h"], horizontal=True)
    col_ = {"Temperature °C": "temp", "Rain mm": "rain", "Humidity %": "hum", "Wind km/h": "wind"}[metric]
    sd = df[col_ + "_sd"]
    fw = go.Figure()
    fw.add_trace(go.Scatter(x=df["time"], y=df[col_] + 1.5 * sd, line=dict(width=0), showlegend=False))
    fw.add_trace(go.Scatter(x=df["time"], y=(df[col_] - 1.5 * sd).clip(lower=0), fill="tonexty", line=dict(width=0),
                            fillcolor="rgba(63,208,224,.25)", name="Model disagreement"))
    fw.add_trace(go.Scatter(x=df["time"], y=df[col_], name=metric, line=dict(color="#3fd0e0", width=4)))
    fw.update_layout(height=320, hovermode="x unified", paper_bgcolor="rgba(0,0,0,0)",
                     plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    fw.update_xaxes(rangeslider_visible=True)
    st.plotly_chart(fw, width="stretch")

    tt = st.slider("Time travel: drag to any hour", 0, len(df) - 1, 0)
    r_ = df.iloc[tt]
    st.write(f"**{r_['time']:%A %d %b, %I %p}**")
    t1_, t2_, t3_, t4_ = st.columns(4)
    t1_.markdown(card("Temperature", f"{r_['temp']:.0f}°C", "#ffc857"), unsafe_allow_html=True)
    t2_.markdown(card("Rain", f"{r_['rain']:.1f} mm", "#3fd0e0"), unsafe_allow_html=True)
    t3_.markdown(card("Humidity", f"{r_['hum']:.0f}%"), unsafe_allow_html=True)
    t4_.markdown(card("Wind", f"{r_['wind']:.0f} km/h"), unsafe_allow_html=True)

    st.subheader("Predicted soil moisture for each bed")
    sim, rows_w = {}, []
    for i in range(n_beds):
        c = CROPS[crop_names[i]]; m = S.beds[i]["moist"]; path = []
        for rr, ee in zip(df["rain"], df["et"]):      # bucket model: rain adds, evaporation removes
            m = float(np.clip(m + (.8 * rr - ee * c["kc"]) * 100 / 60, 5, 100)); path.append(m)
        sim[i] = path
        j = next((j_ for j_, v_ in enumerate(path) if v_ < c["low"]), None)
        adv = ("No watering needed" if j is None else "Water now" if j < 6 else
               f"Water before {(df['time'].iloc[j] - pd.Timedelta(hours=2)):%a %I %p}")
        rows_w.append({"Bed": f"Bed {i+1}", "Crop": crop_names[i], "Now %": round(S.beds[i]["moist"]),
                       "Lowest %": round(min(path)), "Goes dry at": "stays OK" if j is None else f"{df['time'].iloc[j]:%a %I %p}",
                       "Advice": adv})
    fs = go.Figure()
    for i, p_ in sim.items(): fs.add_trace(go.Scatter(x=df["time"], y=p_, name=f"Bed {i+1}", line=dict(width=3)))
    fs.add_trace(go.Bar(x=df["time"], y=df["rain"] * 10, name="Rain (×10)", marker_color="rgba(58,123,213,.5)"))
    fs.update_layout(height=300, hovermode="x unified", yaxis_title="Soil moisture %", paper_bgcolor="rgba(0,0,0,0)",
                     plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    st.plotly_chart(fs, width="stretch")
    st.dataframe(pd.DataFrame(rows_w), width="stretch", hide_index=True)

    st.subheader("Farm risk calendar")
    risk = pd.DataFrame({"Heat 35°C+": (df["temp"] >= 35) * 1,
                         "Fungal disease (humid and warm)": ((df["hum"] >= 85) & df["temp"].between(18, 28)) * 1,
                         "Strong wind": (df["wind"] >= wlim) * 1, "Heavy rain 5 mm/h+": (df["rain"] >= 5) * 1})
    fh = go.Figure(go.Heatmap(z=risk.T.values, x=df["time"], y=list(risk.columns),
                              colorscale=[[0, "#12323a"], [1, "#ff6b6b"]], showscale=False))
    fh.update_layout(height=230, margin=dict(l=0, r=0, t=10, b=0), paper_bgcolor="rgba(0,0,0,0)",
                     font=dict(color="#e8f4f2"))
    st.plotly_chart(fh, width="stretch")
    tips = {"Heat 35°C+": "Shade net on the roof and water early morning.",
            "Fungal disease (humid and warm)": "Water only in the morning, space plants for airflow, remove wet leaves.",
            "Strong wind": "Stake tall plants and secure drip lines and shade nets.",
            "Heavy rain 5 mm/h+": "Check roof drainage and pause irrigation."}
    hit = False
    for name_, tip in tips.items():
        n_h = int(risk[name_].sum())
        if n_h: hit = True; st.warning(f"**{name_}**: {n_h} hours in the next {horizon} h. {tip}")
    if not hit: st.success("No weather risks in this window.")

    if st.button("🤖 Ask AI for my 72-hour weather plan"):
        with st.spinner("AI is thinking…"):
            st.write(ask_ai("Using this forecast, give a simple hour-aware plan for the next 3 days: watering, "
                            "protection and any disease risk. Mention the forecast confidence.",
                            context_text() + f"\n\nForecast ({wname}, what-if {dT:+}°C, rain x{rx}): max temp {df['temp'].max():.0f}, "
                            f"rain {df['rain'].sum():.1f} mm, peak wind {df['wind'].max():.0f}, confidence {conf:.0f}%.\n"
                            + pd.DataFrame(rows_w).to_string(index=False)
                            + "\nRisk hours: " + str({k_: int(v_) for k_, v_ in risk.sum().items()})))
