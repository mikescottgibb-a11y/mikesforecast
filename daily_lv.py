#!/usr/bin/env python3
"""Daily Report LV: fetch the La Ventana forecast (Playa Central + La Tuna), build the report in the
Mike's Forecast style and render it to daily/lv-YYYY-MM-DD.png for the morning email.
Runs in GitHub Actions (needs matplotlib + playwright). Standard data source: Open-Meteo.
"""
import json, math, os, subprocess, sys, urllib.request
from datetime import date, datetime
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches
from matplotlib import font_manager

# Early beach correction: the beach sensors have been blowing ~1.5x the model average at La Ventana.
# Provisional (from the first scored days); refined as more days come in.
BEACH = 1.5

BANDS = [(0, 10, "#8796a5", "Too light"), (10, 13, "#3d8fe6", "Foil"), (13, 20, "#25b8a6", "Getting There"),
         (20, 25, "#3cc95f", "It's On"), (25, 30, "#148a3c", "Solid"), (30, 60, "#ffd23f", "Firing")]
BG, PANEL, LINE, INK, MUTE, SKY, WARN = "#103a63", "#0d3257", "#2b5f8f", "#f3f8fc", "#9fbad1", "#8fd3ff", "#ffd166"
for f in font_manager.findSystemFonts():
    if "Inter" in f:
        font_manager.fontManager.addfont(f)
matplotlib.rcParams["font.family"] = "Inter"


def hl(h):
    h = int(h)
    return f"{(h - 1) % 12 + 1}{'am' if h < 12 else 'pm'}"


def draw_chart(src, out):
    d = json.load(open(src))
    spots = d["spots"]
    fig, axes = plt.subplots(len(spots), 1, figsize=(7.2, 2.9 * len(spots)), dpi=150, facecolor=BG)
    axes = [axes] if len(spots) == 1 else axes
    top = max([x for s in spots for x in s["gust"] + s["hi"] + [c * BEACH for c in s["cons"]] if x is not None] + [15])
    ymax = max(20, min(40, int(top / 5 + 1.5) * 5))
    for ax, s in zip(axes, spots):
        h = s["hours"]
        ax.set_facecolor(PANEL)
        for lo, hi, col, name in BANDS:
            if lo >= ymax:
                break
            ax.axhspan(lo, min(hi, ymax), color=col, alpha=0.24, lw=0)
            ax.add_patch(matplotlib.patches.Rectangle((h[-1] + 0.03, lo + 0.15), 0.09, min(hi, ymax) - lo - 0.3, color=col, clip_on=False, lw=0))
            ax.text(h[-1] + 0.2, (lo + min(hi, ymax)) / 2, name, va="center", ha="left", fontsize=7.5,
                    color=col if col != "#8796a5" else MUTE, fontweight="bold")
        ax.grid(axis="y", color=LINE, lw=0.6, alpha=0.6)
        ax.fill_between(h, s["lo"], s["hi"], color=SKY, alpha=0.18, lw=0, label="Model range")
        ax.plot(h, s["gust"], color=WARN, lw=1.3, ls="--", label="Gusts")
        ax.plot(h, s["cons"], color=SKY, lw=2.8, label="Model forecast", zorder=3)
        ax.plot(h, [c * BEACH for c in s["cons"]], color="#ff5c8a", lw=2.2, ls=(0, (4, 2)), label="Beach estimate", zorder=3)
        for x, y, dr in list(zip(h, s["cons"], s["dir"]))[2:-1:2]:
            ax.annotate(f"{y:.0f} {dr}", (x, y), textcoords="offset points", xytext=(0, 7), ha="center", fontsize=7, color=INK)
        ax.set_xlim(h[0], h[-1])
        ax.set_ylim(0, ymax)
        ax.set_xticks(h[::2])
        ax.set_xticklabels([hl(x) for x in h[::2]], fontsize=8, color=MUTE)
        ax.tick_params(axis="y", labelsize=8, colors=MUTE)
        ax.set_ylabel("knots", fontsize=8, color=MUTE)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        for sp in ("left", "bottom"):
            ax.spines[sp].set_color(LINE)
        ax.set_title(s["name"], loc="left", fontsize=10, color=INK, fontweight="bold")
        leg = ax.legend(loc="upper left", fontsize=7.5, frameon=False, ncol=4)
        for t in leg.get_texts():
            t.set_color(INK)
    fig.suptitle(f"Mike's Forecast  ·  Today at La Ventana  ·  {d['date']}", x=0.01, ha="left", fontsize=12, color=INK, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 0.93, 0.97))
    fig.savefig(out, facecolor=BG)





RATINGS = [(10, "#8796a5", "#13212e", "Too light"), (13, "#3d8fe6", "#ffffff", "Foil"), (20, "#25b8a6", "#04231f", "Getting There"),
           (25, "#3cc95f", "#062a12", "It's On"), (30, "#148a3c", "#ffffff", "Solid"), (999, "#ffd23f", "#2a2000", "Firing")]
BG, CARD, LINE, INK, MUTE, SKY = "#103a63", "#0d3257", "#2b5f8f", "#f3f8fc", "#9fbad1", "#8fd3ff"
HERE = os.path.dirname(os.path.abspath(__file__))


def rating(k):
    for hi, bg, fg, name in RATINGS:
        if k < hi:
            return bg, fg, name


def hl(h):
    return f"{(h - 1) % 12 + 1}{'am' if h < 12 else 'pm'}"


def mean(a):
    a = [x for x in a if x is not None]
    return sum(a) / len(a) if a else 0


def day_summary(rows):
    """Session 11-17: average, best 3-hour block, peak, gust, direction."""
    ses = [r for r in rows if 11 <= int(r["t"][11:13]) <= 17]
    avg = mean([r["c"] for r in ses])
    best = max(range(len(rows) - 2), key=lambda i: mean([rows[j]["c"] for j in range(i, i + 3)]))
    blk = rows[best:best + 3]
    h0 = int(blk[0]["t"][11:13])
    dirs = [r["d"] for r in ses]
    return {"avg": avg, "best_from": h0, "best_to": h0 + 3, "best": mean([r["c"] for r in blk]),
            "peak": max(r["c"] for r in rows), "gust": max(r["g"] for r in rows),
            "dir": max(set(dirs), key=dirs.count), "spread": mean([r["hi"] - r["lo"] for r in ses])}


def factors_text(f, prev, spread):
    """One short plain-language line on what's driving the day."""
    if not f:
        return ""
    g = f["grad"]
    if g >= 6:
        p = "Strong north push down the Gulf"
    elif g >= 3:
        p = "Moderate north push down the Gulf"
    elif g >= 1:
        p = "Weak north push"
    else:
        p = "No real north push"
    if prev is not None:
        d = g - prev["grad"]
        if d <= -2:
            p += ", easing from the day before"
        elif d >= 2:
            p += ", building from the day before"
    gi = int(round(g))
    bits = [f"{p} ({'+' if gi > 0 else ''}{gi} hPa Yuma to La Ventana)"]
    if f["lapse"] >= 10:
        bits.append("warm, well-mixed afternoon helps the wind reach the water")
    elif f["lapse"] < 7:
        bits.append("stable air could keep wind off the water")
    if f["w850"] >= 20 and (f["d850"] >= 300 or f["d850"] <= 60):
        bits.append("strong north flow aloft to tap into")
    if f["lowc"] >= 50:
        bits.append("low cloud may cap the afternoon heating")
    if spread >= 7:
        bits.append("models split, so lower confidence")
    s = "; ".join(bits) + "."
    return s[0].upper() + s[1:]


def pill(k):
    bg, fg, name = rating(k)
    return f'<span style="display:inline-block;background-color:{bg};background-image:linear-gradient({bg},{bg});color:{fg};font-weight:700;font-size:13px;padding:3px 10px;border-radius:7px">{name}</span>'


def main(raw_path, y_path, outdir, f_path=None):
    raw = json.load(open(raw_path))
    fac = json.load(open(f_path)) if f_path and os.path.exists(f_path) else {}
    days = sorted({r["t"][:10] for r in next(iter(raw.values()))})
    today = days[0]
    dlabel = lambda d: date.fromisoformat(d).strftime("%a %b %-d")
    # chart
    chart = {"date": dlabel(today), "spots": []}
    for name, rows in raw.items():
        r = [x for x in rows if x["t"].startswith(today)]
        chart["spots"].append({"name": name, "hours": [int(x["t"][11:13]) for x in r], "cons": [x["c"] for x in r],
                               "lo": [x["lo"] for x in r], "hi": [x["hi"] for x in r], "gust": [x["g"] for x in r], "dir": [x["d"] for x in r]})
    cj = os.path.join(outdir, f"today-{today}.json")
    png = os.path.join(outdir, f"morning-{today}.png")
    json.dump(chart, open(cj, "w"))
    draw_chart(cj, png)

    # today cards
    cards = ""
    for name, rows in raw.items():
        s = day_summary([x for x in rows if x["t"].startswith(today)])
        est = s["avg"] * BEACH
        bg, fg, rname = rating(est)
        conf = "models agree" if s["spread"] < 4 else "models disagree a bit" if s["spread"] < 7 else "models disagree"
        cards += f'''<td width="50%" valign="top" style="padding:4px">
<div style="background-color:{CARD};background-image:linear-gradient({CARD},{CARD});border:1px solid {LINE};border-radius:10px;overflow:hidden">
<div style="background-color:{bg};background-image:linear-gradient({bg},{bg});color:{fg};font-weight:700;font-size:12.5px;padding:4px 10px">{rname}</div>
<div style="padding:6px 10px 8px;color:{INK}">
<div style="color:{MUTE};font-size:11.5px">{name}</div>
<div style="font-size:20px;font-weight:400;line-height:1.15">~{est:.0f} <span style="font-size:12.5px">kn {s["dir"]} beach est.</span></div>
<div style="color:{MUTE};font-size:11.5px;margin-top:2px">Model {s["avg"]:.0f} kn · best {hl(s["best_from"])}–{hl(s["best_to"])} (~{s["best"] * BEACH:.0f} beach est.) · model gusts to {s["gust"]:.0f}</div>
<div style="color:{MUTE};font-size:11px;margin-top:2px">{conf}</div>
</div></div></td>'''

    # next three days
    nxt = ""
    for i, d in enumerate(days[1:4], start=1):
        cells = ""
        spreads = []
        for name, rows in raw.items():
            s = day_summary([x for x in rows if x["t"].startswith(d)])
            spreads.append(s["spread"])
            cells += f'<div style="margin:6px 0">{pill(s["avg"] * BEACH)} <span style="color:{INK};font-size:14px">&nbsp;{name}: <b>~{s["avg"] * BEACH:.0f} kn {s["dir"]}</b> beach est.</span><span style="color:{MUTE};font-size:12px"> · model {s["avg"]:.0f} · best {hl(s["best_from"])}–{hl(s["best_to"])}</span></div>'
        why = factors_text(fac.get(d), fac.get(days[i - 1]), max(spreads))
        why_html = f'<div style="color:{MUTE};font-size:12px;margin-top:4px;line-height:1.4">{why}</div>' if why else ""
        nxt += f'<div style="background-color:{CARD};background-image:linear-gradient({CARD},{CARD});border:1px solid {LINE};border-radius:12px;padding:10px 14px;margin:8px 6px"><div style="color:{SKY};font-weight:700;font-size:14px">{dlabel(d)}</div>{cells}{why_html}</div>'

    # yesterday performance
    if y_path and os.path.exists(y_path):
        y = json.load(open(y_path))
        rows = ""
        for s in y["spots"]:
            ok = rating(s["forecast_avg"])[2] == rating(s["beach_avg"])[2]
            rows += f'<div style="margin:6px 0;color:{INK};font-size:14px">{"✅" if ok else "❌"} <b>{s["name"]}</b>: forecast {s["forecast_avg"]:.0f} kn {pill(s["forecast_avg"])} &nbsp;vs beach {s["beach_avg"]:.0f} kn {pill(s["beach_avg"])}<div style="color:{MUTE};font-size:12px">peak {s["forecast_peak"]:.0f} forecast vs {s["beach_peak"]:.0f} measured{" · " + s["note"] if s.get("note") else ""}</div></div>'
        perf = f'<div style="color:{MUTE};font-size:13px;margin-bottom:4px">{y["date"]}, 9 am to sunset, vs the iKitesurf beach sensors</div>{rows}'
    else:
        perf = f'<div style="color:{MUTE};font-size:13px">No check yet: the first evening check runs tonight, so tomorrow\'s email will show how today went.</div>'

    html = f'''<meta name="color-scheme" content="only light"><meta name="supported-color-schemes" content="light"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" bgcolor="{BG}" style="background-color:{BG};background-image:linear-gradient({BG},{BG});width:100%"><tr><td align="center" bgcolor="{BG}" style="background-color:{BG};background-image:linear-gradient({BG},{BG});padding:18px 10px">
<div style="max-width:640px;margin:0 auto;text-align:left;font-family:'Hanken Grotesk',Inter,Helvetica,Arial,sans-serif;color:{INK};background-color:{BG};background-image:linear-gradient({BG},{BG})">
<div style="margin:0 6px 6px"><a href="https://mikesforecast.com"><img src="https://mikesforecast.com/icons/logo-email.png" width="220" alt="Mike's Forecast" style="display:block;width:220px;height:auto;border:0"></a></div>
<div style="color:{MUTE};font-size:13px;margin:0 6px 14px">La Ventana morning update · {dlabel(today)}</div>
<h2 style="font-size:20px;margin:6px 6px 4px;color:{INK}">Today At A Glance</h2>
<div style="color:{MUTE};font-size:12px;margin:0 6px 6px">Session average 11 am–5 pm.</div>
<div style="color:#ffd166;font-size:12px;margin:0 6px 8px">⚠ Ratings use an early beach estimate (model × 1.5, from our first checks against the beach). Model numbers shown too; this gets tighter as data comes in.</div>
<table width="100%" cellspacing="0" cellpadding="0"><tr>{cards}</tr></table>
<div style="margin:10px 6px"><img src="cid:att0" width="100%" style="max-width:640px;border-radius:12px;display:block" alt="Today's expected wind"></div>
<h2 style="font-size:20px;margin:16px 6px 4px;color:{INK}">Next 3 Days</h2>
{nxt}
<h2 style="font-size:20px;margin:16px 6px 4px;color:{INK}">How We Did Yesterday</h2>
<div style="background-color:{CARD};background-image:linear-gradient({CARD},{CARD});border:1px solid {LINE};border-radius:12px;padding:10px 14px;margin:8px 6px">{perf}</div>
<div style="color:{MUTE};font-size:11px;margin:16px 6px 0"><a href="https://mikesforecast.com" style="color:{SKY}">mikesforecast.com</a> · Weather data by Open-Meteo.com</div>
</div></td></tr></table>'''
    hp = os.path.join(outdir, f"morning-{today}.html")
    open(hp, "w").write(html)
    print(png)
    print(hp)



MODELS = ["ecmwf_ifs025", "gfs_seamless", "icon_seamless", "gem_seamless"]
COMPASS = ["N","NNE","NE","ENE","E","ESE","SE","SSE","S","SSW","SW","WSW","W","WNW","NW","NNW"]
SPOTS = {"Playa Central": (24.050, -109.990), "La Tuna": (24.020, -109.975)}


def get(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            if i == 3:
                raise
            import time; time.sleep(5 * (i + 1))


def fetch_spot(la, lo):
    j = get(f"https://api.open-meteo.com/v1/forecast?latitude={la}&longitude={lo}&hourly=wind_speed_10m,wind_direction_10m,wind_gusts_10m&models={','.join(MODELS)}&wind_speed_unit=kn&timezone=America%2FMazatlan&forecast_days=4")
    h = j["hourly"]; rows = []
    for i, t in enumerate(h["time"]):
        if not 9 <= int(t[11:13]) <= 17:
            continue
        v = [h[f"wind_speed_10m_{m}"][i] for m in MODELS if h.get(f"wind_speed_10m_{m}") and h[f"wind_speed_10m_{m}"][i] is not None]
        g = [h[f"wind_gusts_10m_{m}"][i] for m in MODELS if h.get(f"wind_gusts_10m_{m}") and h[f"wind_gusts_10m_{m}"][i] is not None]
        ds = [h[f"wind_direction_10m_{m}"][i] for m in MODELS if h.get(f"wind_direction_10m_{m}") and h[f"wind_direction_10m_{m}"][i] is not None]
        if not v:
            continue
        d = (math.degrees(math.atan2(sum(math.sin(math.radians(x)) for x in ds), sum(math.cos(math.radians(x)) for x in ds))) + 360) % 360 if ds else 0
        rows.append({"t": t, "c": round(sum(v) / len(v), 1), "lo": min(v), "hi": max(v), "g": round(sum(g) / len(g), 1) if g else 0, "d": COMPASS[round(d / 22.5) % 16]})
    return rows


def fetch_factors():
    base = "https://api.open-meteo.com/v1/forecast?timezone=America%2FMazatlan&forecast_days=4&models=ecmwf_ifs025&wind_speed_unit=kn"
    lv = get(base + "&latitude=24.05&longitude=-109.99&hourly=pressure_msl,temperature_2m,temperature_850hPa,wind_speed_850hPa,wind_direction_850hPa,cloud_cover_low")["hourly"]
    yu = get(base + "&latitude=32.7&longitude=-114.6&hourly=pressure_msl")["hourly"]
    out = {}
    for i, t in enumerate(lv["time"]):
        if t[11:13] == "13":
            out[t[:10]] = {"grad": round(yu["pressure_msl"][i] - lv["pressure_msl"][i], 1), "lapse": round(lv["temperature_2m"][i] - lv["temperature_850hPa"][i], 1),
                           "w850": round(lv["wind_speed_850hPa"][i]), "d850": round(lv["wind_direction_850hPa"][i]), "lowc": lv["cloud_cover_low"][i]}
    return out


def render(html_path, png_path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 680, "height": 900}, device_scale_factor=2)
        pg.goto("file://" + os.path.abspath(html_path))
        pg.wait_for_timeout(1500)
        pg.screenshot(path=png_path, full_page=True)
        b.close()


if __name__ == "__main__":
    root = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(root, "daily"); work = os.path.join(root, "daily", "_work")
    os.makedirs(work, exist_ok=True)
    raw = {n: fetch_spot(*ll) for n, ll in SPOTS.items()}
    rp = os.path.join(work, "raw.json"); json.dump(raw, open(rp, "w"))
    fp = os.path.join(work, "factors.json"); json.dump(fetch_factors(), open(fp, "w"))
    main(rp, None, work, fp)
    today = sorted({r["t"][:10] for r in raw["Playa Central"]})[0]
    html = os.path.join(work, f"morning-{today}.html")
    s = open(html).read()
    s = s.replace("cid:att0", f"morning-{today}.png")
    s = s.replace("https://mikesforecast.com/icons/logo-email.png", "../../icons/logo-email.png")
    # drop the yesterday box: the email adds it from private data
    i = s.find('<h2 style="font-size:20px;margin:16px 6px 4px;color:#f3f8fc">How We Did Yesterday</h2>')
    if i > 0:
        k = s.find("</div>", s.find("<div", i + 10)) + 6
        j = s.find("</div>", k) + 6
        s = s[:i] + s[j:]
    s = s.replace("<meta name=", '<link href="https://fonts.googleapis.com/css2?family=Hanken+Grotesk:wght@300;400;700&display=swap" rel="stylesheet"><meta name=', 1)
    open(html, "w").write(s)
    png = os.path.join(out, f"lv-{today}.png")
    render(html, png)
    import shutil; shutil.copy(png, os.path.join(out, "lv-latest.png"))
    print(png)
