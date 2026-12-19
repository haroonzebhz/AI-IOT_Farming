"""
RoofDrip AI - Smart rooftop drip irrigation app (3D look, analytics, free Groq AI)
Run:  streamlit run app.py
"""
import os, time, random
import numpy as np
import pandas as pd
import requests
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="RoofDrip AI", page_icon="💧", layout="wide")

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
    api_key = st.text_input("Groq API key (free)", type="password",
                            value=os.getenv("GROQ_API_KEY", ""),
                            help="Get one free at console.groq.com/keys")
    model = st.selectbox("Free AI model", ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"])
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

S = st.session_state

def tick():
    """Simulate (or read) one time step of sensors."""
    if live and device_url:
        try:
            data = requests.get(device_url, timeout=4).json()   # expects {"moisture":[..]}
            for i, m in enumerate(data["moisture"][:n_beds]):
                S.beds[i]["moist"] = float(m)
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
    row = {f"Bed {i+1}": b["moist"] for i, b in enumerate(S.beds)}
    S.hist.loc[S.hist.index[-1] + pd.Timedelta(hours=1)] = row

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
        return "Please paste your free Groq API key in the left sidebar first."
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

t1, t2, t3, t4, t5 = st.tabs(["🏠 3D Rooftop", "📊 Analytics", "🌦 Weather & Plan", "🤖 AI Advisor", "🔧 Setup guide"])

with t1:
    left, right = st.columns([3, 1.2])
    left.plotly_chart(rooftop_3d(), use_container_width=True)
    with right:
        st.markdown("**Valves** (tap to water)")
        for i, b in enumerate(S.beds):
            b["valve"] = st.toggle(f"Bed {i+1} · {crop_names[i]}", b["valve"], key=f"v{i}")
        st.caption("Colour: red dry · yellow low · green good · blue wet")
    gcols = st.columns(min(n_beds, 4))
    for i, b in enumerate(S.beds):
        gcols[i % len(gcols)].plotly_chart(gauge(b["moist"], f"Bed {i+1}", moisture_color(b["moist"])),
                                           use_container_width=True, key=f"g{i}")

with t2:
    h = S.hist
    fig = go.Figure()
    for col in h.columns:
        fig.add_trace(go.Scatter(x=h.index, y=h[col], mode="lines", name=col, line=dict(width=3)))
    fig.add_hline(y=50, line_dash="dot", line_color="#ffc857", annotation_text="Dry line")
    fig.update_layout(title="Soil moisture – last 48 hours", height=360, paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    st.plotly_chart(fig, use_container_width=True)
    a, b_ = st.columns(2)
    wb = pd.DataFrame({"Bed": [f"Bed {i+1}" for i in range(n_beds)], "Litres": [x["litres"] for x in S.beds]})
    f2 = go.Figure(go.Bar(x=wb["Bed"], y=wb["Litres"], marker_color="#3fd0e0"))
    f2.update_layout(title="Water used per bed", height=300, paper_bgcolor="rgba(0,0,0,0)",
                     plot_bgcolor="rgba(18,50,58,.5)", font=dict(color="#e8f4f2"))
    a.plotly_chart(f2, use_container_width=True)
    z = h.tail(24).T.values
    f3 = go.Figure(go.Surface(z=z, colorscale="Tealgrn"))
    f3.update_layout(title="3D moisture surface (beds × hours)", height=300, margin=dict(l=0, r=0, t=40, b=0),
                     paper_bgcolor="rgba(0,0,0,0)", font=dict(color="#e8f4f2"))
    b_.plotly_chart(f3, use_container_width=True)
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
    st.plotly_chart(f4, use_container_width=True)
    st.subheader("Today's irrigation plan")
    st.dataframe(plan(), use_container_width=True, hide_index=True)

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
