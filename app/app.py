"""NYC Travel-Time Ranker (Team 404).

Ranks Citi Bike, Yellow taxi and Uber/Lyft by typical trip time between two NYC taxi zones,
weekdays 4-7 PM, using the historical-median baseline.

Needs in this folder: baseline_zone.csv, baseline_borough.csv, zone_lookup.csv
Optional: zones.geojson (map, from make_zone_geo.py), background.jpg (page background)
Run: streamlit run app.py
"""
import base64
import json
import math
import random
from pathlib import Path

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

# ----------------------------------------------------------------------------- settings
HERE = Path(__file__).parent
MODE_LABEL = {"bike": "Citi Bike", "taxi": "Yellow taxi", "fhv": "Uber/Lyft (FHV)"}
MODE = {
    "Citi Bike": {"c": "#4C8DFF", "ink": "#FFFFFF", "k": "B"},
    "Yellow taxi": {"c": "#FFD23F", "ink": "#1B1600", "k": "T"},
    "Uber/Lyft (FHV)": {"c": "#B79CFF", "ink": "#1A1030", "k": "U"},
}
BASIS = {
    "zone pair": "from real trips between these two zones",
    "other car mode": "estimate based on the other car mode's real trips on this pair",
    "distance estimate": "estimate from distance (few real trips for this exact pair)",
    "borough pair": "rough: borough-to-borough average",
    "model": "predicted by our model (distance, zones, traffic)",
}
START_RGB, END_RGB = [45, 212, 191], [255, 122, 144]
# test month Oct 2025, trained on Jan/Apr/Jul (notebook 04)
BASELINE_METRICS = {
    "Citi Bike": (978_821, 3.89, 0.809),
    "Yellow taxi": (292_571, 5.34, 0.729),
    "Uber/Lyft (FHV)": (332_222, 6.71, 0.735),
}
MAP_KEY = "tripmap"

st.set_page_config(page_title="NYC Travel-Time Ranker", page_icon="🗽", layout="centered")

# ----------------------------------------------------------------------------- styles
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Bebas+Neue&family=Inter:wght@500;600;700;800&family=JetBrains+Mono:wght@700;800&family=Space+Grotesk:wght@600;700&display=swap');
:root{
  --bg:#0D1117; --s1:#151B23; --s2:#1C2430; --s3:#26303D; --line:#2D3846;
  --txt:#E8EDF3; --mut:#93A1B3; --dim:#6B788A;
  --teal:#2DD4BF; --coral:#FF7A90; --good:#3DDC97; --warn:#FFB547; --bad:#FF6B6B;
  --disp:'Bebas Neue',Impact,sans-serif; --head:'Space Grotesk',Inter,sans-serif; --mono:'JetBrains Mono',ui-monospace,monospace;
}
#MainMenu, footer, header[data-testid="stHeader"]{visibility:hidden;height:0}
.stApp{background-color:var(--bg);background-repeat:no-repeat;background-attachment:fixed;font-family:'Inter',system-ui,sans-serif}
.block-container{max-width:920px;padding-top:2rem;padding-bottom:4rem}
.stApp,.stApp p,.stApp li,.stApp span,.stApp label{color:var(--txt);font-weight:600}
.num{font-family:var(--disp);font-weight:400;letter-spacing:.5px;font-variant-numeric:tabular-nums}
.note{font-size:14px;color:var(--dim);line-height:1.55;margin-top:10px;font-weight:500}
.lbl{font-family:var(--mono);font-size:12px;font-weight:800;letter-spacing:1.6px;color:var(--dim);margin:6px 0 8px}

/* motion */
@keyframes up{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
@keyframes grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@keyframes pop{0%{transform:scale(.6);opacity:0}70%{transform:scale(1.06)}100%{transform:scale(1);opacity:1}}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(61,220,151,.55)}70%{box-shadow:0 0 0 10px rgba(61,220,151,0)}100%{box-shadow:0 0 0 0 rgba(61,220,151,0)}}
@keyframes drive{from{transform:translateX(-120px)}to{transform:translateX(1320px)}}
@keyframes driveback{from{transform:translateX(1320px)}to{transform:translateX(-160px)}}
@keyframes twinkle{0%,100%{opacity:.25}50%{opacity:1}}
@keyframes glow{0%,100%{opacity:.55}50%{opacity:1}}
.up{animation:up .55s cubic-bezier(.2,.7,.2,1) both}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}

/* banner */
.banner{position:relative;overflow:hidden;border-radius:26px;border:1.5px solid var(--line);min-height:330px;margin-bottom:22px;
  background:linear-gradient(180deg,#0B1026 0%,#24164A 45%,#5B2A5E 72%,#C2564A 92%,#F29A4A 100%)}
.banner .shade{position:absolute;inset:0;background:linear-gradient(90deg,rgba(8,10,20,.55) 0%,rgba(8,10,20,.15) 60%,transparent 100%)}
.banner svg{position:absolute;left:0;right:0;bottom:0;width:100%;height:auto}
.banner .txt{position:relative;padding:28px 30px 26px;display:flex;flex-direction:column;min-height:330px;box-sizing:border-box}
.eyebrow{display:flex;align-items:center;gap:10px;font-family:var(--mono);font-size:13px;font-weight:800;letter-spacing:1.6px;color:#DCE3EE}
.live{width:9px;height:9px;border-radius:50%;background:var(--good);animation:pulse 2s infinite}
.ttl{font-family:var(--disp);font-size:96px;line-height:.9;letter-spacing:1.5px;margin:14px 0 0;color:#FFF!important;text-shadow:0 4px 30px rgba(0,0,0,.45)}
.ttl em{font-style:normal;color:#FFD23F}
.banner .sub{margin:auto 0 70px;font-size:18px;color:#E3E8F0;max-width:620px;line-height:1.5;text-shadow:0 1px 8px rgba(0,0,0,.6)}
.car{animation:drive 9s linear infinite}
.car.b{animation:driveback 13s linear infinite;animation-delay:-4s}
.car.c{animation:drive 15s linear infinite;animation-delay:-7s}
.tw{animation:twinkle 3.5s ease-in-out infinite}
.bb{animation:glow 2.4s ease-in-out infinite}

/* inputs */
[data-testid="stWidgetLabel"] p{font-family:var(--mono)!important;font-weight:800!important;font-size:12px!important;letter-spacing:1.6px;color:var(--dim)!important}
[data-testid="stSelectbox"] [role="group"], div[data-baseweb="select"]>div{background:var(--s1)!important;border:1.5px solid var(--line)!important;border-radius:14px!important;min-height:56px}
[data-testid="stSelectbox"] input, div[data-baseweb="select"] *{background:transparent!important;color:var(--txt)!important;-webkit-text-fill-color:var(--txt)!important;font-size:18px!important;font-weight:600!important}
[data-testid="stSelectbox"] button,[data-testid="stSelectbox"] svg{color:var(--mut)!important;fill:var(--mut)!important}
[data-testid="stSelectboxVirtualDropdown"], div[data-baseweb="popover"] ul{background:var(--s2)!important;border:1.5px solid var(--line)!important;border-radius:14px!important}
[data-testid="stSelectboxVirtualDropdown"] [role="option"],[data-testid="stSelectboxVirtualDropdown"] [role="option"] *, div[data-baseweb="popover"] li{background:transparent!important;color:var(--txt)!important;font-size:17px!important}
[data-testid="stSelectboxVirtualDropdown"] [role="option"]:hover,[data-testid="stSelectboxVirtualDropdown"] [role="option"][data-focused], div[data-baseweb="popover"] li:hover{background:var(--s3)!important}
.st-key-swap button{background:var(--s2)!important;border:1.5px solid var(--line)!important;border-radius:50%!important;width:56px;height:56px;transition:transform .35s,border-color .2s}
.st-key-swap button:hover{transform:rotate(180deg);border-color:var(--teal)!important}
.st-key-swap button *{color:var(--teal)!important;font-size:24px!important;font-weight:800!important}
.pick{display:flex;gap:10px;align-items:center;font-size:15px;color:var(--mut);margin:2px 0 10px}
.chip{font-family:var(--mono);font-size:12px;font-weight:800;letter-spacing:1px;border-radius:999px;padding:4px 10px;color:#0D1117}

/* tabs */
[role="tablist"]{gap:4px!important;border-bottom:1.5px solid var(--line)}
[role="tab"]{background:transparent!important;padding:12px 18px!important;border-radius:12px 12px 0 0}
[role="tab"] p{font-size:16px!important;font-weight:700!important;color:var(--mut)!important}
[role="tab"][aria-selected="true"] p{color:var(--txt)!important}
.react-aria-SelectionIndicator,[data-baseweb="tab-highlight"]{background:var(--teal)!important;height:3px!important}
[data-baseweb="tab-border"]{display:none}

/* winner card */
.hero{position:relative;overflow:hidden;margin:22px 0 14px;padding:26px 28px;border-radius:22px;background:var(--s1);border:2px solid var(--line)}
.hero:after{content:"";position:absolute;right:-80px;top:-80px;width:340px;height:340px;border-radius:50%;background:radial-gradient(circle,var(--winglow),transparent 65%);pointer-events:none}
.hero .k{font-family:var(--mono);font-size:13px;font-weight:800;letter-spacing:1.6px;color:var(--good)}
.hero .row{display:flex;align-items:center;gap:20px;margin-top:10px}
.hero .m{font-family:var(--head);font-size:38px;font-weight:700;line-height:1.1}
.hero .why{font-size:17px;color:var(--mut);margin-top:6px}
.hero .big{font-size:110px;line-height:.85;margin-left:auto;color:var(--win)}
.hero .big small{font-family:var(--mono);font-size:18px;color:var(--mut);margin-left:6px}
.bul{width:62px;height:62px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-family:var(--disp);font-size:38px;padding-top:4px;box-sizing:border-box;flex:none;animation:pop .5s both}
.bul.sm{width:48px;height:48px;font-size:30px}

/* summary tiles */
.bento{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:22px}
.tile{background:var(--s1);border:1.5px solid var(--line);border-radius:18px;padding:16px 18px}
.tile .t{font-family:var(--mono);font-size:12px;font-weight:800;letter-spacing:1.4px;color:var(--dim)}
.tile .v{font-family:var(--disp);font-size:46px;line-height:1;margin-top:6px;letter-spacing:.5px}
.tile .d{font-size:14px;color:var(--mut);margin-top:4px}

/* mode cards */
.card{display:flex;gap:16px;align-items:center;background:var(--s1);border:1.5px solid var(--line);border-radius:18px;padding:16px 20px;margin-bottom:10px;transition:border-color .2s,transform .2s}
.card:hover{border-color:#43546A;transform:translateY(-2px)}
.card.win{border-color:rgba(61,220,151,.55);background:linear-gradient(90deg,rgba(61,220,151,.08),var(--s1) 55%)}
.card.off{opacity:.55}
.card .body{flex:1;min-width:0}
.card .nm{font-family:var(--head);font-size:22px;font-weight:700}
.track{position:relative;height:18px;border-radius:9px;background:var(--s3);margin:12px 0 6px;overflow:hidden}
.range{position:absolute;top:0;bottom:0;border-radius:9px;transform-origin:left;animation:grow .9s cubic-bezier(.2,.7,.2,1) both}
.med{position:absolute;top:-4px;width:6px;height:26px;margin-left:-3px;border-radius:3px;background:#fff;box-shadow:0 0 0 2px var(--bg);animation:pop .5s both}
.ticks{display:flex;justify-content:space-between;font-family:var(--mono);font-size:13px;color:var(--dim)}
.mins{font-size:58px;text-align:right;line-height:1}
.mins small{display:block;font-size:13px;color:var(--mut);font-weight:500;margin-top:4px;font-family:Inter,sans-serif}

/* sections */
.box{background:var(--s1);border:1.5px solid var(--line);border-radius:20px;padding:20px 22px;margin-top:22px}
.box h4,.sec h4{font-family:var(--head);font-size:22px;font-weight:700;margin:0 0 4px;color:var(--txt)}
.box .hint{font-size:15px;color:var(--mut);margin-bottom:12px}
.st-key-makeit{margin-top:30px;padding:26px 26px 18px!important;border-radius:24px;border:1.5px solid var(--line);
  background:linear-gradient(180deg,rgba(21,27,35,.97) 0%,rgba(21,27,35,.80) 50%,rgba(36,22,74,.35) 100%),var(--sky2) bottom center/100% auto no-repeat,#151B23}
.ot{display:flex;align-items:center;gap:14px;margin:10px 0;background:rgba(13,17,23,.55);border:1.5px solid var(--line);border-radius:16px;padding:10px 14px}
.ot .n{width:150px;font-family:var(--head);font-size:16px;font-weight:700;flex:none}
.ot .bar{flex:1;height:30px;border-radius:10px;background:var(--s3);overflow:hidden;position:relative}
.ot .fill{height:100%;border-radius:10px;transform-origin:left;animation:grow .8s cubic-bezier(.2,.7,.2,1) both}
.ot .p{width:84px;text-align:right;font-size:40px}
.verdict{margin-top:12px;padding:14px 18px;border-radius:16px;background:rgba(61,220,151,.1);border:1.5px solid rgba(61,220,151,.4);font-family:var(--head);font-size:19px;font-weight:700}
.verdict b{color:var(--good)}
[data-testid="stSlider"] [role="slider"], [data-testid="stSlider"] div[style*="translate(-50%"]{background:var(--teal)!important;box-shadow:0 0 0 6px rgba(45,212,191,.18)!important}
[data-testid="stSliderThumbValue"], [data-testid="stSliderThumbValue"] *{font-family:var(--disp)!important;font-size:26px!important;color:var(--teal)!important}
.legend{display:flex;flex-wrap:wrap;gap:10px 22px;margin:4px 0 12px;font-size:16px}
.dot{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:8px;vertical-align:middle}
.foot{margin-top:46px;text-align:center;font-family:var(--disp);font-size:34px;letter-spacing:6px;color:var(--mut)}
.foot span{color:var(--teal)}
@media (max-width:700px){.bento{grid-template-columns:1fr}.hero .big{font-size:64px}.ttl{font-size:60px}}
</style>
"""


# ----------------------------------------------------------------------------- data
@st.cache_data
def load():
    zone = pd.read_csv(HERE / "baseline_zone.csv")
    boro = pd.read_csv(HERE / "baseline_borough.csv")
    look = pd.read_csv(HERE / "zone_lookup.csv", keep_default_na=False)
    need = {"baseline_zone.csv": (zone, {"mode", "pu_zone", "do_zone", "med", "p10", "p90"}),
            "baseline_borough.csv": (boro, {"mode", "pu_b", "do_b", "med", "p10", "p90"}),
            "zone_lookup.csv": (look, {"zone", "borough", "zone_name"})}
    for name, (df, cols) in need.items():
        missing = cols - set(df.columns)
        if missing:
            raise ValueError(f"{name} is missing columns {sorted(missing)}; it has {list(df.columns)}")
    look["zone"] = look["zone"].astype(int)
    return zone, boro, look


@st.cache_data
def load_zones():
    p = HERE / "zones.geojson"
    if not p.exists():
        return None
    gj = json.loads(p.read_text())
    cent = {int(f["properties"]["zone_id"]): (f["properties"]["lat"], f["properties"]["lon"]) for f in gj["features"]}
    return gj, cent


@st.cache_data
def local_image(*names):
    kinds = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp"}
    for name in names:
        p = HERE / name
        if p.exists():
            return f"data:image/{kinds[p.suffix.lower()]};base64," + base64.b64encode(p.read_bytes()).decode()
    return None


def miles(a, b):
    (la1, lo1), (la2, lo2) = a, b
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


@st.cache_data
def mode_models():
    """Zones each mode serves, a minutes-vs-miles line per mode, and taxi/Uber time ratios."""
    zone, _, _ = load()
    zones = load_zones()
    served = {m: set(g.pu_zone.astype(int)) | set(g.do_zone.astype(int)) for m, g in zone.groupby("mode")}

    fits = {}
    if zones is not None:
        cent = zones[1]
        for m, g in zone.groupby("mode"):
            pts = [(miles(cent[int(a)], cent[int(b)]), med, lo / med, hi / med)
                   for a, b, med, lo, hi in zip(g.pu_zone, g.do_zone, g.med, g.p10, g.p90)
                   if int(a) in cent and int(b) in cent and int(a) != int(b) and med > 0]
            pts = [p for p in pts if p[0] > 0.3]
            if len(pts) < 30:
                continue
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            n, mx, my = len(xs), sum(xs) / len(xs), sum(ys) / len(ys)
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / max(sum((x - mx) ** 2 for x in xs), 1e-9)
            if slope <= 0:
                continue
            low_ratio = sorted(p[2] for p in pts)[n // 2]
            high_ratio = sorted(p[3] for p in pts)[n // 2]
            fits[m] = (max(my - slope * mx, 0.0), slope, low_ratio, high_ratio)

    ratios = {}
    wide = zone.pivot_table(index=["pu_zone", "do_zone"], columns="mode", values=["med", "p10", "p90"])
    for a, b in [("taxi", "fhv"), ("fhv", "taxi")]:
        if ("med", a) not in wide or ("med", b) not in wide:
            continue
        both = wide.dropna(subset=[("med", a), ("med", b)])
        if len(both) >= 30:
            ratios[(a, b)] = tuple(float((both[(k, a)] / both[(k, b)]).median()) for k in ("med", "p10", "p90"))
    return served, fits, ratios


# ----------------------------------------------------------------------------- prediction
def pair_row(zone, mode, pu, do):
    rows = zone[(zone["mode"] == mode) & (zone.pu_zone == pu) & (zone.do_zone == do)]
    return rows.iloc[0] if len(rows) else None


def predict(zone, boro, look, pu, do):
    """Baseline prediction. Order: real zone pair > other car mode > distance > borough average.
    Replace this function to plug in the model."""
    served, fits, ratios = mode_models()
    zones = load_zones()
    cent = zones[1] if zones is not None else {}
    boro_of = dict(zip(look.zone, look.borough))
    rows, missing = [], []

    def add(mode, med, low, high, basis):
        rows.append({"mode": MODE_LABEL[mode], "minutes": float(med), "low": float(low), "high": float(high), "based on": basis})

    for mode in MODE_LABEL:
        r = pair_row(zone, mode, pu, do)
        if r is not None:
            add(mode, r["med"], r["p10"], r["p90"], "zone pair")
            continue
        if pu not in served.get(mode, set()) or do not in served.get(mode, set()):
            missing.append(MODE_LABEL[mode])
            continue
        other = {"taxi": "fhv", "fhv": "taxi"}.get(mode)
        o = pair_row(zone, other, pu, do) if other else None
        if o is not None and (mode, other) in ratios:
            km, k10, k90 = ratios[(mode, other)]
            add(mode, o["med"] * km, o["p10"] * k10, o["p90"] * k90, "other car mode")
            continue
        if mode in fits and pu in cent and do in cent:
            a, b, lr, hr = fits[mode]
            est = a + b * miles(cent[pu], cent[do])
            add(mode, est, est * lr, est * hr, "distance estimate")
            continue
        b = boro[(boro["mode"] == mode) & (boro.pu_b == boro_of[pu]) & (boro.do_b == boro_of[do])]
        if len(b):
            add(mode, b.iloc[0]["med"], b.iloc[0]["p10"], b.iloc[0]["p90"], "borough pair")
        else:
            missing.append(MODE_LABEL[mode])

    df = pd.DataFrame(rows, columns=["mode", "minutes", "low", "high", "based on"])
    return df.sort_values("minutes").reset_index(drop=True), missing


@st.cache_resource
def load_ranker():
    """Dev's model ranker, if rank_modes.py and the models folder are next to app.py."""
    if not (HERE / "rank_modes.py").exists() or not (HERE / "models" / "model_spec.json").exists():
        return None
    try:
        import sys
        sys.path.insert(0, str(HERE))
        from rank_modes import ModeRanker
        return ModeRanker(str(HERE / "models"))
    except Exception as e:
        print("model ranker not loaded:", e)
        return None


def predict_model(ranker, pu, do):
    """Model prediction: average p10/p50/p90 over weekday 4-7 PM, then rank. Returns None if it fails."""
    import rank_modes as rm
    try:
        q = pd.DataFrame([(pu, do, h, d) for h in ranker.spec["hours"] for d in rm.WEEKDAYS],
                         columns=["pu_zone", "do_zone", "hour", "dow"])
        p = ranker.predict_many(q)
        if p.empty:
            return None
        avg = p.groupby("mode")[["p10", "p50", "p90"]].mean().reset_index()
        avg[["pu_zone", "do_zone", "hour", "dow"]] = [pu, do, 0, 0]
        ranked = rm.rank_modes(avg).sort_values("rank")
    except Exception as e:
        print("model prediction failed:", e)
        return None
    df = pd.DataFrame({"mode": ranked["mode"].map(MODE_LABEL), "minutes": ranked["p50"], "low": ranked["p10"],
                       "high": ranked["p90"], "based on": "model"}).reset_index(drop=True)
    df.attrs["confidence"] = ranked["confidence"].iloc[0]
    missing = [MODE_LABEL[m] for m in MODE_LABEL if m not in set(ranked["mode"])]
    return df, missing


def on_time_chance(t, lo, med, hi):
    """Rough P(trip <= t) by joining the 10th/50th/90th percentiles with straight lines."""
    pts = [(lo - (med - lo), 0.0), (lo, 0.1), (med, 0.5), (hi, 0.9), (hi + (hi - med), 1.0)]
    if t <= pts[0][0]:
        return 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if t <= x1:
            return y0 + (y1 - y0) * (t - x0) / max(x1 - x0, 1e-9)
    return 1.0


# ----------------------------------------------------------------------------- drawings
def bullet(mode, cls=""):
    m = MODE[mode]
    return f'<div class="bul {cls}" style="background:{m["c"]};color:{m["ink"]}">{m["k"]}</div>'


def skyline_svg():
    """Animated skyline for the top banner."""
    rnd = random.Random(7)
    W, H, G = 1200, 260, 228
    ink = "#0F1424"
    p = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">']
    x = 0
    while x < W:
        w, h = rnd.randint(34, 70), rnd.randint(50, 120)
        p.append(f'<rect x="{x}" y="{G - h}" width="{w}" height="{h}" fill="#2A1F45" opacity=".85"/>')
        x += w + rnd.randint(0, 6)
    p += [f'<path d="M520 {G}V120h16V96h10V70h8V40h6V8h4v32h6v30h8v26h10v24h16V{G}z" fill="{ink}"/>',
          f'<path d="M690 {G}V128h12V104h8V86l16-34 16 34v18h8v24h12V{G}z" fill="{ink}"/><path d="M726 52l4-28 4 28z" fill="{ink}"/>',
          f'<path d="M140 {G}L152 58h40l12 {G - 58}z" fill="{ink}"/><rect x="170" y="14" width="4" height="44" fill="{ink}"/>']
    x = 0
    while x < W:
        w, h = rnd.randint(40, 90), rnd.randint(40, 105)
        if 500 < x < 590 or 680 < x < 760 or 130 < x < 210:
            x += w
            continue
        p.append(f'<rect x="{x}" y="{G - h}" width="{w}" height="{h}" fill="{ink}"/>')
        for wy in range(G - h + 8, G - 6, 11):
            for wx in range(x + 6, x + w - 6, 10):
                if rnd.random() < .33:
                    col = rnd.choice(["#FFD36B", "#FFE9A8", "#9FD3FF"])
                    tw = f' class="tw" style="animation-delay:{rnd.uniform(0, 3.5):.2f}s"' if rnd.random() < .25 else ""
                    p.append(f'<rect{tw} x="{wx}" y="{wy}" width="4" height="5" fill="{col}" opacity=".85"/>')
        x += w + rnd.randint(0, 4)
    for bx, by, bw, bh, col in [(880, 150, 54, 34, "#FF3D7F"), (944, 140, 40, 46, "#2DD4BF"),
                                (996, 158, 60, 28, "#FFD23F"), (300, 160, 46, 30, "#4C8DFF")]:
        p.append(f'<rect class="bb" x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="3" fill="{col}" '
                 f'style="animation-delay:{rnd.uniform(0, 2):.2f}s;filter:drop-shadow(0 0 8px {col})"/>')
    p.append(f'<rect x="0" y="{G}" width="{W}" height="{H - G}" fill="#0A0D16"/>'
             f'<path d="M0 {G + 16}H{W}" stroke="#3A4256" stroke-width="2" stroke-dasharray="18 14"/>')
    p.append(f'<g class="car"><rect x="0" y="{G + 4}" width="46" height="12" rx="4" fill="#FFD23F"/>'
             f'<rect x="10" y="{G - 2}" width="24" height="8" rx="3" fill="#FFD23F"/><rect x="18" y="{G - 6}" width="8" height="4" fill="#FFF"/>'
             f'<circle cx="11" cy="{G + 17}" r="4" fill="#111"/><circle cx="36" cy="{G + 17}" r="4" fill="#111"/></g>')
    p.append(f'<g class="car b"><rect x="0" y="{G + 20}" width="44" height="11" rx="4" fill="#B79CFF"/>'
             f'<rect x="9" y="{G + 15}" width="24" height="7" rx="3" fill="#B79CFF"/>'
             f'<circle cx="10" cy="{G + 32}" r="4" fill="#111"/><circle cx="34" cy="{G + 32}" r="4" fill="#111"/></g>')
    p.append(f'<g class="car c" fill="none" stroke="#4C8DFF" stroke-width="2.5"><circle cx="8" cy="{G + 11}" r="6"/>'
             f'<circle cx="30" cy="{G + 11}" r="6"/><path d="M8 {G + 11}L16 {G}H26L30 {G + 11}M16 {G}L19 {G + 11}"/></g>')
    p.append("</svg>")
    return "".join(p)


def flat_skyline(color):
    """Plain skyline silhouette as a data URI (card and page backgrounds)."""
    rnd = random.Random(3)
    W, H = 1600, 260
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}"><g fill="{color}">']
    x = 0
    while x < W:
        w, h = rnd.randint(36, 90), rnd.randint(50, 150)
        p.append(f'<rect x="{x}" y="{H - h}" width="{w}" height="{h}"/>')
        x += w + rnd.randint(0, 5)
    p += [f'<path d="M700 {H}V110h18V84h12V56h9V22h6V0h4v22h6v34h9v28h12v26h18V{H}z"/>',
          f'<path d="M930 {H}V120h14V94h10V74l18-40 18 40v20h10v26h14V{H}z"/>',
          f'<path d="M260 {H}L274 40h46l14 {H - 40}z"/><rect x="295" y="0" width="4" height="40"/>',
          "</g></svg>"]
    return "url(data:image/svg+xml;base64," + base64.b64encode("".join(p).encode()).decode() + ")"


def page_background():
    photo = local_image("background.webp", "background.jpg", "background.jpeg", "background.png")
    if photo:
        layers = (f"linear-gradient(180deg,rgba(13,17,23,.50) 0%,rgba(13,17,23,.72) 40%,rgba(13,17,23,.86) 100%),"
                  f"url({photo})")
        size, pos = "cover,cover", "center,center 40%"
    else:
        layers = (f"{flat_skyline('#1A2433')},radial-gradient(900px 500px at 12% -8%,rgba(45,212,191,.13),transparent 60%),"
                  f"radial-gradient(800px 500px at 100% 0%,rgba(183,156,255,.12),transparent 60%)")
        size, pos = "100% auto,auto,auto", "bottom center,0 0,0 0"
    return (f"<style>.stApp{{background-image:{layers}!important;background-size:{size}!important;"
            f"background-position:{pos}!important}}:root{{--sky2:{flat_skyline('#3B2C6B')}}}</style>")


def route_map(zones, pu, do, view=None):
    gj, cent = zones
    if pu not in cent or do not in cent:
        return None
    only = lambda zid: {"type": "FeatureCollection",
                        "features": [f for f in gj["features"] if int(f["properties"]["zone_id"]) == zid]}
    (la1, lo1), (la2, lo2) = cent[pu], cent[do]
    if view is None:
        span = max(abs(la1 - la2), abs(lo1 - lo2) * 0.76, 0.02)
        view = {"latitude": (la1 + la2) / 2, "longitude": (lo1 + lo2) / 2,
                "zoom": min(13.0, max(9.3, math.log2(492 / (2.4 * span))))}
    st.session_state.map_view = view
    layers = [
        pdk.Layer("GeoJsonLayer", gj, id="zones", stroked=True, filled=True, get_fill_color=[255, 255, 255, 10],
                  get_line_color=[255, 255, 255, 55], line_width_min_pixels=1, pickable=True,
                  auto_highlight=True, highlight_color=[45, 212, 191, 60]),
        pdk.Layer("GeoJsonLayer", only(pu), filled=True, stroked=True, get_fill_color=START_RGB + [120],
                  get_line_color=START_RGB + [255], line_width_min_pixels=3),
        pdk.Layer("GeoJsonLayer", only(do), filled=True, stroked=True, get_fill_color=END_RGB + [120],
                  get_line_color=END_RGB + [255], line_width_min_pixels=3),
        pdk.Layer("ArcLayer", [{"s": [lo1, la1], "t": [lo2, la2]}], get_source_position="s", get_target_position="t",
                  get_source_color=START_RGB, get_target_color=END_RGB, get_width=6, get_height=0.55),
        pdk.Layer("ScatterplotLayer", [{"p": [lo1, la1], "c": START_RGB}, {"p": [lo2, la2], "c": END_RGB}],
                  get_position="p", get_fill_color="c", get_radius=220, radius_min_pixels=8, stroked=True,
                  get_line_color=[255, 255, 255], line_width_min_pixels=3),
    ]
    return pdk.Deck(layers=layers, initial_view_state=pdk.ViewState(**view, pitch=40, bearing=-12),
                    map_style="https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
                    tooltip={"text": "{zone}\n{borough}"})


def rgb(hex_color):
    h = hex_color.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


@st.cache_data(show_spinner="Ranking every zone...")
def fastest_from(pu):
    zone, boro, look = load()
    zones = load_zones()
    cent = zones[1] if zones is not None else {}
    names = dict(zip(look.zone, look.zone_name))
    rows = []
    for do in sorted(int(z) for z in look.zone if 1 <= z <= 263 and z != pu):
        res, _ = predict(zone, boro, look, pu, do)
        dist = miles(cent[pu], cent[do]) if pu in cent and do in cent else None
        for i, r in res.iterrows():
            rows.append({"do": do, "zone_name": names.get(do, str(do)), "mode": r["mode"], "minutes": r["minutes"],
                         "low": r["low"], "high": r["high"], "based on": r["based on"], "rank": i + 1, "miles": dist})
    return pd.DataFrame(rows, columns=["do", "zone_name", "mode", "minutes", "low", "high", "based on", "rank", "miles"])


def city_map(zones, pu, table):
    gj, cent = zones
    best = table[table["rank"] == 1].set_index("do")
    feats = []
    for f in gj["features"]:
        z = int(f["properties"]["zone_id"])
        if z == pu:
            fill, txt = START_RGB + [235], "Your start"
        elif z in best.index:
            b = best.loc[z]
            est = "" if b["based on"] == "zone pair" else " (estimate)"
            fill, txt = rgb(MODE[b["mode"]]["c"]) + [175], f'{b["mode"]}, about {b["minutes"]:.0f} min{est}'
        else:
            fill, txt = [255, 255, 255, 14], "No data"
        feats.append({**f, "properties": {**f["properties"], "fill": fill, "fastest": txt}})
    la, lo = cent.get(pu, (40.73, -73.94))
    layer = pdk.Layer("GeoJsonLayer", {"type": "FeatureCollection", "features": feats}, id="fastest",
                      filled=True, stroked=True, get_fill_color="properties.fill", get_line_color=[13, 17, 23, 220],
                      line_width_min_pixels=0.6, pickable=True, auto_highlight=True, highlight_color=[255, 255, 255, 70])
    return pdk.Deck(layers=[layer], initial_view_state=pdk.ViewState(latitude=la, longitude=lo, zoom=10.2),
                    map_style="https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
                    tooltip={"text": "{zone}\n{fastest}"})


def time_chart(table, do):
    d = table.dropna(subset=["miles"])
    scale = alt.Scale(domain=list(MODE), range=[MODE[m]["c"] for m in MODE])
    x = alt.X("miles:Q", title="Distance from your start (miles)")
    y = alt.Y("minutes:Q", title="Typical trip time (min)")
    pts = alt.Chart(d).mark_circle(size=42, opacity=0.7).encode(
        x=x, y=y, color=alt.Color("mode:N", scale=scale, legend=alt.Legend(orient="top", title=None)),
        tooltip=[alt.Tooltip("zone_name:N", title="To"), alt.Tooltip("mode:N", title="Mode"),
                 alt.Tooltip("minutes:Q", title="Minutes", format=".0f"), alt.Tooltip("miles:Q", title="Miles", format=".1f")])
    mark = alt.Chart(d[d["do"] == do]).mark_point(size=260, filled=False, strokeWidth=2.5, color="#FFFFFF").encode(x=x, y=y)
    return ((pts + mark).properties(height=360)
            .configure(background="#151B23", padding=18)
            .configure_view(strokeWidth=0)
            .configure_axis(labelColor="#93A1B3", titleColor="#93A1B3", gridColor="#2D3846", domainColor="#2D3846",
                            labelFontSize=13, titleFontSize=13)
            .configure_legend(labelColor="#E8EDF3", labelFontSize=14, symbolSize=140))


def explore_tab(zones, pu, do, start_label):
    table = fastest_from(pu)
    if table.empty:
        st.info("No trip history from this zone.")
        return
    wins = table[table["rank"] == 1]["mode"].value_counts()
    legend = "".join(f'<span><span class="dot" style="background:{MODE[m]["c"]}"></span>{m}: fastest to <b>{wins.get(m, 0)}</b> zones</span>'
                     for m in MODE)
    st.markdown(f'<div class="box up"><h4>Fastest from {start_label}</h4>'
                '<div class="hint">Every zone is colored by the mode that gets there fastest at rush hour. Hover a zone for the time.</div>'
                f'<div class="legend">{legend}</div></div>', unsafe_allow_html=True)
    if zones is not None:
        st.pydeck_chart(city_map(zones, pu, table), height=480)
    st.markdown('<div class="box up"><h4>Trip time by distance</h4>'
                '<div class="hint">One dot per destination and mode. The white ring is the trip you picked.</div></div>',
                unsafe_allow_html=True)
    st.altair_chart(time_chart(table, do), width="stretch")


# ----------------------------------------------------------------------------- trip selection
def init_state(labels, find):
    st.session_state.setdefault("start", find("Times Sq") or labels[0])
    st.session_state.setdefault("end", find("JFK Airport") or labels[min(1, len(labels) - 1)])
    st.session_state.setdefault("pick_next", "from")
    st.session_state.setdefault("last_pick", None)


def swap():
    st.session_state.start, st.session_state.end = st.session_state.end, st.session_state.start


def clicked_zone():
    try:
        objs = st.session_state[MAP_KEY]["selection"]["objects"].get("zones", [])
    except Exception:
        return None
    if not objs:
        return None
    props = objs[0].get("properties", objs[0]) if isinstance(objs[0], dict) else {}
    try:
        return int(props.get("zone_id"))
    except (TypeError, ValueError):
        return None


def apply_map_click(label_of):
    """First click on the map sets FROM, the next sets TO."""
    zid = clicked_zone()
    if zid is None:
        st.session_state.last_pick = None
        return
    if zid == st.session_state.last_pick or zid not in label_of:
        return
    st.session_state.last_pick = zid
    if st.session_state.pick_next == "from":
        st.session_state.start, st.session_state.pick_next = label_of[zid], "to"
    else:
        st.session_state.end, st.session_state.pick_next = label_of[zid], "from"


# ----------------------------------------------------------------------------- page sections
def header():
    st.markdown(
        f'<div class="banner up">{skyline_svg()}<div class="shade"></div><div class="txt">'
        '<div class="eyebrow"><span class="live"></span>WEEKDAYS · 4 TO 7 PM · NEW YORK CITY</div>'
        '<div class="ttl">Bike, taxi <em>or</em> Uber?</div>'
        '<div class="sub">Pick two places, or click them on the map. We rank Citi Bike, Yellow taxi and Uber/Lyft by how '
        'long the trip usually takes at rush hour, learned from millions of 2025 trips.</div></div></div>',
        unsafe_allow_html=True)


def trip_picker(labels):
    c1, c2, c3 = st.columns([12, 2, 12], vertical_alignment="bottom")
    c1.selectbox("FROM", labels, key="start")
    c2.button("⇄", key="swap", on_click=swap, help="Swap from and to")
    c3.selectbox("TO", labels, key="end")


def map_section(zones, pu, do):
    if zones is None:
        st.markdown('<div class="note">Map is off. Run <b>python make_zone_geo.py</b> once in this folder, then refresh.</div>',
                    unsafe_allow_html=True)
        return
    nxt = st.session_state.pick_next
    chip = ('<span class="chip" style="background:var(--teal)">FROM</span>' if nxt == "from"
            else '<span class="chip" style="background:var(--coral)">TO</span>')
    st.markdown(f'<div class="pick">Click a zone on the map to set {chip} next. '
                '<span>Hover to see names · scroll to zoom</span></div>', unsafe_allow_html=True)
    hold = st.session_state.get("map_view") if nxt == "to" else None
    deck = route_map(zones, pu, do, hold)
    if deck is None:
        return
    try:
        st.pydeck_chart(deck, height=460, on_select="rerun", selection_mode="single-object", key=MAP_KEY)
    except TypeError:
        st.pydeck_chart(deck)


def winner_card(res):
    best = res.iloc[0]
    if len(res) > 1:
        gap = res.iloc[1]["minutes"] - best["minutes"]
        why = (f"About {gap:.0f} min faster than {res.iloc[1]['mode']}." if gap >= 1
               else f"Basically tied with {res.iloc[1]['mode']}.")
    else:
        why = "The only mode with trip history for this pair."
    sure = {"clear": " Clear call.", "likely": " Likely call.", "toss-up": " Close call."}.get(res.attrs.get("confidence"), "")
    why += sure
    c = MODE[best["mode"]]["c"]
    tag = " · ESTIMATE" if best["based on"] not in ("zone pair", "model") else ""
    st.markdown(
        f'<div class="hero up" style="--win:{c};--winglow:{c}33;border-color:{c}66">'
        f'<div class="k">FASTEST AT RUSH HOUR{tag}</div><div class="row">{bullet(best["mode"])}'
        f'<div><div class="m">{best["mode"]}</div><div class="why">{why}</div></div>'
        f'<div class="big num">{best["minutes"]:.0f}<small>min</small></div></div></div>', unsafe_allow_html=True)


def summary_tiles(res, zones, pu, do):
    best = res.iloc[0]
    saves = res["minutes"].max() - best["minutes"]
    dist = miles(zones[1][pu], zones[1][do]) if zones and pu in zones[1] and do in zones[1] else None
    saved_tile = (("TIME SAVED", f"{saves:.0f} min", "vs. the slowest mode") if len(res) > 1
                  else ("TIME SAVED", "Only option", "no other mode is ranked for this trip"))
    tiles = [saved_tile,
             ("USUAL RANGE", f"{best['low']:.0f}–{best['high']:.0f} min", f"{best['mode']}, most trips land here"),
             ("DISTANCE", f"{dist:.1f} mi" if dist else "—",
              "straight line between zones" if dist else "add zones.geojson to see this")]
    st.markdown('<div class="bento">' + "".join(
        f'<div class="tile up" style="animation-delay:{.08 * (i + 1):.2f}s"><div class="t">{t}</div>'
        f'<div class="v">{v}</div><div class="d">{d}</div></div>' for i, (t, v, d) in enumerate(tiles)) + '</div>',
        unsafe_allow_html=True)


def mode_cards(res, missing):
    top = max(10, math.ceil(res["high"].max() / 10) * 10)
    cards = []
    for i, r in res.iterrows():
        c, d = MODE[r["mode"]]["c"], .25 + .1 * i
        lo, hi, md = r["low"] / top * 100, r["high"] / top * 100, r["minutes"] / top * 100
        cards.append(
            f'<div class="card up {"win" if i == 0 else ""}" style="animation-delay:{d:.2f}s">{bullet(r["mode"], "sm")}'
            f'<div class="body"><div class="nm">{r["mode"]}</div>'
            f'<div class="track"><div class="range" style="left:{lo:.1f}%;width:{max(hi - lo, 1):.1f}%;background:{c};'
            f'box-shadow:0 0 18px -2px {c};animation-delay:{d + .15:.2f}s"></div>'
            f'<div class="med" style="left:{md:.1f}%;animation-delay:{d + .6:.2f}s"></div></div>'
            f'<div class="ticks"><span>0</span><span>{top // 2}</span><span>{top} min</span></div>'
            f'<div class="note" style="margin-top:4px">Usually {r["low"]:.0f} to {r["high"]:.0f} min · {BASIS[r["based on"]]}</div></div>'
            f'<div class="mins num">{r["minutes"]:.0f}<small>min, typical</small></div></div>')
    for m in missing:
        why = ("Not ranked for this trip (too far, or a zone Citi Bike doesn't serve)." if m == "Citi Bike"
               else "Not ranked for this trip (no trip history or too far).")
        cards.append(f'<div class="card off">{bullet(m, "sm")}<div class="body"><div class="nm">{m}</div>'
                     f'<div class="note">{why}</div></div><div class="mins" style="font-size:18px;color:var(--dim)">no data</div></div>')
    st.markdown('<div class="lbl">ALL MODES, FASTEST FIRST</div>' + "".join(cards) +
                '<div class="note">White tick = typical (median) trip. Colored bar = the usual range (10th to 90th percentile).</div>',
                unsafe_allow_html=True)
    return top


def make_it_section(res, top):
    with st.container(key="makeit"):
        st.markdown('<div class="sec"><h4>Will I make it on time?</h4></div>', unsafe_allow_html=True)
        hi_end = int(max(top, res["minutes"].min() + 15))
        default = min(int(round(res["minutes"].min() + 5)), hi_end)
        budget = st.slider("MINUTES I HAVE", 5, hi_end, default, step=1)
        bars, chances = [], []
        for i, r in res.iterrows():
            p = on_time_chance(budget, r["low"], r["minutes"], r["high"])
            chances.append((r["mode"], p))
            col = "var(--good)" if p >= .8 else "var(--warn)" if p >= .5 else "var(--bad)"
            bars.append(f'<div class="ot">{bullet(r["mode"], "sm")}<div class="n">{r["mode"]}</div><div class="bar">'
                        f'<div class="fill" style="width:{max(p * 100, 1):.0f}%;background:{col};animation-delay:{.08 * i:.2f}s"></div></div>'
                        f'<div class="p num" style="color:{col}">{p * 100:.0f}%</div></div>')
        best_m, best_p = max(chances, key=lambda x: x[1])
        st.markdown("".join(bars) + f'<div class="verdict">With {budget} min, your best bet is <b>{best_m}</b> '
                    f'({best_p * 100:.0f}% chance of making it).</div>', unsafe_allow_html=True)


@st.cache_data
def load_eval():
    """Vaibhav's evaluation (notebook 08): eval_summary.csv, saved next to app.py. None if missing."""
    p = HERE / "eval_summary.csv"
    if not p.exists():
        return None
    try:
        d = pd.read_csv(p)
        need = {"mode", "model", "trips", "MAE", "coverage"}
        return d if need <= set(d.columns) else None
    except Exception as e:
        print("eval_summary.csv not loaded:", e)
        return None


def _metric_row(name, width_pct, color, text, name_w=110):
    return (f'<div class="ot"><div class="n" style="width:{name_w}px;color:var(--mut)">{name}</div><div class="bar">'
            f'<div class="fill" style="width:{width_pct:.0f}%;background:{color}"></div></div>'
            f'<div class="p num" style="color:{color if color.startswith("var(--") else "inherit"}">{text}</div></div>')


def accuracy_tab():
    ev = load_eval()
    st.markdown('<div class="box up"><h4>How close are the predictions?</h4>'
                '<div class="hint">Trained on January, April and July 2025, tested on October 2025 (weekdays, 4 to 7 PM).'
                + (' Our model is compared with a simple baseline: the median of past trips on the same pair of zones.'
                   if ev is not None else '') + '</div></div>', unsafe_allow_html=True)
    if ev is None:
        mae_max = max(v[1] for v in BASELINE_METRICS.values()) * 1.25
        rows = []
        for i, (m, (n, mae, cov)) in enumerate(BASELINE_METRICS.items()):
            ok = "var(--good)" if cov >= 0.8 else "var(--warn)"
            rows.append(
                f'<div class="card up" style="animation-delay:{.1 * i:.2f}s">{bullet(m, "sm")}<div class="body">'
                f'<div class="nm">{m} <span class="note">{n:,} test trips</span></div>'
                + _metric_row("Avg. error", mae / mae_max * 100, MODE[m]["c"], f"{mae:.1f}")
                + _metric_row("In range", cov * 100, ok, f"{cov * 100:.0f}%") + '</div></div>')
        st.markdown("".join(rows), unsafe_allow_html=True)
        return

    mae_max = ev["MAE"].max() * 1.25
    rows = []
    for i, (key, m) in enumerate(MODE_LABEL.items()):
        d = ev[ev["mode"] == key].set_index("model")
        if "gbm" not in d.index or "baseline" not in d.index:
            continue
        g, b = d.loc["gbm"], d.loc["baseline"]
        ok = "var(--good)" if g["coverage"] >= 0.8 else "var(--warn)"
        gain = ""
        if "MAE_gain" in d.columns and pd.notna(g.get("MAE_gain")):
            gain = (f'<div class="note" style="margin-top:6px">Model is {g["MAE_gain"]:.1f} min closer on average'
                    + (f' (95% range {g["gain_lo"]:.1f} to {g["gain_hi"]:.1f})' if pd.notna(g.get("gain_lo")) else "") + '</div>')
        rows.append(
            f'<div class="card up" style="animation-delay:{.1 * i:.2f}s">{bullet(m, "sm")}<div class="body">'
            f'<div class="nm">{m} <span class="note">{int(g["trips"]):,} test trips</span></div>'
            + _metric_row("Model error", g["MAE"] / mae_max * 100, MODE[m]["c"], f'{g["MAE"]:.1f}')
            + _metric_row("Baseline error", b["MAE"] / mae_max * 100, "var(--mut)", f'{b["MAE"]:.1f}')
            + _metric_row("In range", g["coverage"] * 100, ok, f'{g["coverage"] * 100:.0f}%')
            + gain + '</div></div>')
    st.markdown("".join(rows), unsafe_allow_html=True)
    st.caption("Error is the average miss in minutes (lower is better). In range is the share of real trips inside the "
               "10th to 90th percentile range; the goal is 80%.")
    figs = [("08_mae_gain.png", "How much the model beats the baseline"),
            ("08_mae_by_distance.png", "Error by trip length"),
            ("08_coverage_by_history.png", "Range coverage by how much history a pair has")]
    shown = [(HERE / "figures" / f, t) for f, t in figs if (HERE / "figures" / f).exists()]
    if shown:
        with st.expander("More charts"):
            for path, cap in shown:
                st.image(str(path), caption=cap)


def about_tab():
    st.markdown(
        '<div class="box up"><h4>Where the numbers come from</h4><div class="hint" style="line-height:1.7">'
        '• <b>Citi Bike</b> trip data, 2025 (NYC files)<br>'
        '• <b>Yellow taxi</b> trips from NYC TLC, weekdays 4 to 7 PM<br>'
        '• <b>Uber/Lyft</b> (High Volume FHV) trips from NYC TLC, weekdays 4 to 7 PM<br>'
        '• <b>Traffic counts</b> from NYC DOT, matched to zones<br>'
        '• Everything is mapped to the 263 NYC <b>taxi zones</b>.<br><br>'
        '<b>How a prediction is made:</b> a quantile LightGBM model (gradient-boosted trees) predicts the 10th, 50th '
        'and 90th percentile trip time for each mode, from the two zones, their boroughs, the hour, the weekday, the '
        'distance between them and traffic. Nine models in all, trained on January, April and July 2025 and tested on '
        'October. Modes are ranked by their typical (median) time. A mode is not ranked for trips longer than almost all '
        'of its training trips (like Citi Bike to JFK). If the model files are missing, the app falls back to the '
        'historical median for each zone pair.'
        '</div></div>', unsafe_allow_html=True)


def main():
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(page_background(), unsafe_allow_html=True)
    try:
        zone_df, boro_df, lookup = load()
    except Exception as e:
        st.error(f"Could not load the data files: {e}")
        st.stop()

    lookup["label"] = lookup["zone_name"] + " (" + lookup["borough"] + ")"
    lookup = lookup[lookup.zone.between(1, 263)].sort_values("label")
    labels = lookup["label"].tolist()
    by_label = dict(zip(lookup["label"], lookup["zone"]))
    label_of = dict(zip(lookup["zone"], lookup["label"]))
    find = lambda text: next((s for s in labels if s.startswith(text) or text in s), None)

    init_state(labels, find)
    apply_map_click(label_of)

    header()
    trip_picker(labels)
    pu, do = int(by_label[st.session_state.start]), int(by_label[st.session_state.end])
    if pu == do:
        st.info("Pick two different places.")
        st.stop()

    zones = load_zones()
    map_section(zones, pu, do)

    ranker = load_ranker()
    out = predict_model(ranker, pu, do) if ranker else None
    res, missing = out if out else predict(zone_df, boro_df, lookup, pu, do)
    if res.empty:
        st.warning("No trip history for this pair in any mode.")
        st.stop()

    tab_trip, tab_city, tab_acc, tab_about = st.tabs(["Your trip", "Fastest from here", "How accurate is this?", "About the data"])
    with tab_trip:
        winner_card(res)
        summary_tiles(res, zones, pu, do)
        top = mode_cards(res, missing)
        make_it_section(res, top)
    with tab_city:
        explore_tab(zones, pu, do, st.session_state.start)
    with tab_acc:
        accuracy_tab()
    with tab_about:
        about_tab()

    st.markdown('<div class="foot">TEAM <span>404</span></div>', unsafe_allow_html=True)


main()