#!/usr/bin/env python3
"""Daily forecast-vs-observed log for Mike's Forecast.

Runs once a day (GitHub Actions). For every spot on the site it records, hour by hour
for the previous local day:
  - the forecast the four models made about a day ahead (Open-Meteo "previous runs")
  - what the nearest public weather station measured (NWS for US spots, airport
    METARs for BCS)
It also logs pressure and temperature at a few context stations (Portland, Troutdale,
The Dalles, Pasco, Kahului) so gradient rules can be tuned later.

Output (appended, one run per day):
  data/forecast_log.csv   one row per spot per hour
  data/context_log.csv    one row per context station per hour
Spots are read from index.html, so new spots are picked up automatically.
Standard library only.
"""
import csv, json, math, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
UA = {"User-Agent": "mikesforecast.com forecast log (github.com/mikescottgibb-a11y/mikesforecast)",
      "Accept": "application/geo+json, application/json"}
MODELS = ["ecmwf_ifs025", "gfs_seamless", "icon_seamless", "gem_seamless"]
TZ = {"wa": "America/Los_Angeles", "or": "America/Los_Angeles", "cr": "America/Los_Angeles",
      "lv": "America/Mazatlan", "mu": "Pacific/Honolulu"}
# BCS has no NWS coverage: use airport METARs (far away and inland, so a rough proxy).
METAR_FOR = {"Los Barriles": "MMSD"}
METAR_DEFAULT = "MMLP"
CONTEXT = ["KPDX", "KTTD", "K4S2", "KDLS", "KPSC", "KAST", "PHOG"]
MAX_KM = 60
MAX_KM_REGION = {"mu": 25}  # don't fall back to another island's airport
# Spots whose nearest station isn't in the Weather Service's list for that point.
STATION_OVERRIDE = {"Florence South Jetty": "K6S2", "Tokeland": "KHQM"}


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                print("  failed:", url[:120], e, file=sys.stderr)
                return None
            time.sleep(3 * (i + 1))


def km(a, b, c, d):
    r = math.pi / 180
    x = math.sin((c - a) * r / 2) ** 2 + math.cos(a * r) * math.cos(c * r) * math.sin((d - b) * r / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))


def to_kn(q):
    if not q or q.get("value") is None:
        return None
    u, v = q.get("unitCode", ""), q["value"]
    return v / 1.852 if "km_h" in u else v * 1.94384 if "m_s" in u else v


def mean_dir(ds):
    ds = [d for d in ds if d is not None]
    if not ds:
        return None
    s = sum(math.sin(math.radians(d)) for d in ds)
    c = sum(math.cos(math.radians(d)) for d in ds)
    return round((math.degrees(math.atan2(s, c)) + 360) % 360)


def r1(x):
    return "" if x is None else round(x, 1)


def spots_from_page():
    html = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    regions = [(m.start(), m.group(1)) for m in re.finditer(r"\b(wa|or|cr|lv|mu):\{", html)]
    out = []
    for m in re.finditer(r'\{name:"([^"]+)"[^{}]*?lat:(-?[\d.]+),lon:(-?[\d.]+)', html):
        reg = [k for p, k in regions if p < m.start()]
        if reg:
            out.append({"region": reg[-1], "name": m.group(1), "lat": float(m.group(2)), "lon": float(m.group(3))})
    return out


def forecast(spot, day, tz):
    q = urllib.parse.urlencode({
        "latitude": spot["lat"], "longitude": spot["lon"],
        "hourly": "wind_speed_10m_previous_day1,wind_gusts_10m_previous_day1,wind_direction_10m_previous_day1",
        "models": ",".join(MODELS), "wind_speed_unit": "kn", "timezone": tz,
        "start_date": day, "end_date": day})
    j = get("https://previous-runs-api.open-meteo.com/v1/forecast?" + q)
    rows = {}
    if not j or "hourly" not in j:
        return rows
    h = j["hourly"]
    for i, t in enumerate(h["time"]):
        sp = {m: h.get(f"wind_speed_10m_previous_day1_{m}", [None] * 99)[i] for m in MODELS}
        vals = [v for v in sp.values() if v is not None]
        gusts = [h.get(f"wind_gusts_10m_previous_day1_{m}", [None] * 99)[i] for m in MODELS]
        gusts = [g for g in gusts if g is not None]
        rows[int(t[11:13])] = {
            "fc": sum(vals) / len(vals) if vals else None, **{f"fc_{m.split('_')[0]}": sp[m] for m in MODELS},
            "fc_gust": sum(gusts) / len(gusts) if gusts else None,
            "fc_dir": mean_dir([h.get(f"wind_direction_10m_previous_day1_{m}", [None] * 99)[i] for m in MODELS])}
    return rows


_station_cache = {}


def nearest_station(spot):
    key = (spot["lat"], spot["lon"])
    if key in _station_cache:
        return _station_cache[key]
    if spot["name"] in STATION_OVERRIDE:
        sid = STATION_OVERRIDE[spot["name"]]
        j = get(f"https://api.weather.gov/stations/{sid}")
        d = None
        if j:
            lon, lat = j["geometry"]["coordinates"][:2]
            d = km(spot["lat"], spot["lon"], lat, lon)
        _station_cache[key] = [(d, sid, sid)]
        return _station_cache[key]
    limit = MAX_KM_REGION.get(spot["region"], MAX_KM)
    st = None
    p = get(f"https://api.weather.gov/points/{spot['lat']:.4f},{spot['lon']:.4f}")
    if p:
        s = get(p["properties"]["observationStations"])
        if s:
            cands = []
            for f in s.get("features", []):
                lon, lat = f["geometry"]["coordinates"][:2]
                d = km(spot["lat"], spot["lon"], lat, lon)
                if d <= limit:
                    cands.append((d, f["properties"]["stationIdentifier"], f["properties"]["name"]))
            cands.sort()
            st = cands[:3]
    _station_cache[key] = st
    return st


_obs_cache = {}


def nws_obs(sid, start, end, tz):
    """Hourly obs for one NWS station: {hour: {...}} averaging reports within each local hour."""
    if sid in _obs_cache:
        return _obs_cache[sid]
    q = urllib.parse.urlencode({"start": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")})
    j = get(f"https://api.weather.gov/stations/{sid}/observations?{q}")
    by = {}
    for f in (j or {}).get("features", []):
        p = f["properties"]
        t = datetime.fromisoformat(p["timestamp"]).astimezone(ZoneInfo(tz))
        b = by.setdefault((t.date().isoformat(), t.hour), {"s": [], "g": [], "d": [], "t": [], "p": []})
        for k, v in (("s", to_kn(p.get("windSpeed"))), ("g", to_kn(p.get("windGust"))),
                     ("d", (p.get("windDirection") or {}).get("value")),
                     ("t", (p.get("temperature") or {}).get("value")),
                     ("p", ((p.get("barometricPressure") or {}).get("value") or (p.get("seaLevelPressure") or {}).get("value")))):
            if v is not None:
                b[k].append(v)
    out = {}
    for k, b in by.items():
        out[k] = {"obs": sum(b["s"]) / len(b["s"]) if b["s"] else None,
                  "obs_gust": max(b["g"]) if b["g"] else None, "obs_dir": mean_dir(b["d"]),
                  "temp_c": sum(b["t"]) / len(b["t"]) if b["t"] else None,
                  "pres_hpa": sum(b["p"]) / len(b["p"]) / 100 if b["p"] else None}
    _obs_cache[sid] = out
    return out


def metar_obs(sid, tz):
    if sid in _obs_cache:
        return _obs_cache[sid]
    j = get(f"https://aviationweather.gov/api/data/metar?ids={sid}&format=json&hours=48") or []
    by = {}
    for m in j:
        t = datetime.fromtimestamp(m["obsTime"], timezone.utc).astimezone(ZoneInfo(tz))
        b = by.setdefault((t.date().isoformat(), t.hour), {"s": [], "g": [], "d": [], "t": [], "p": []})
        if isinstance(m.get("wspd"), (int, float)):
            b["s"].append(m["wspd"])
        if isinstance(m.get("wgst"), (int, float)):
            b["g"].append(m["wgst"])
        if isinstance(m.get("wdir"), (int, float)):
            b["d"].append(m["wdir"])
        if isinstance(m.get("temp"), (int, float)):
            b["t"].append(m["temp"])
        if isinstance(m.get("altim"), (int, float)):
            b["p"].append(m["altim"] * 100)
    out = {k: {"obs": sum(b["s"]) / len(b["s"]) if b["s"] else None, "obs_gust": max(b["g"]) if b["g"] else None,
               "obs_dir": mean_dir(b["d"]), "temp_c": sum(b["t"]) / len(b["t"]) if b["t"] else None,
               "pres_hpa": sum(b["p"]) / len(b["p"]) / 100 if b["p"] else None} for k, b in by.items()}
    _obs_cache[sid] = out
    return out


def append(path, header, rows):
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerows(rows)


def main():
    os.makedirs(DATA, exist_ok=True)
    now = datetime.now(timezone.utc)
    start, end = now - timedelta(hours=60), now
    header = ["date", "hour", "region", "spot", "station", "station_km", "fc_cons", "fc_ecmwf", "fc_gfs",
              "fc_icon", "fc_gem", "fc_gust", "fc_dir", "obs", "obs_gust", "obs_dir", "obs_temp_c"]
    rows, done = [], set()
    log_path = os.path.join(DATA, "forecast_log.csv")
    if os.path.exists(log_path):
        with open(log_path) as f:
            done = {(r["date"], r["spot"]) for r in csv.DictReader(f)}
    for spot in spots_from_page():
        tz = TZ.get(spot["region"], "UTC")
        day = (now.astimezone(ZoneInfo(tz)) - timedelta(days=1)).date().isoformat()
        if (day, spot["name"]) in done:
            continue
        fc = forecast(spot, day, tz)
        if spot["region"] == "lv":
            sid = METAR_FOR.get(spot["name"], METAR_DEFAULT)
            stations = [(None, sid, sid)]
            obs_by = {sid: metar_obs(sid, tz)}
        else:
            stations = nearest_station(spot) or []
            obs_by = {s[1]: nws_obs(s[1], start, end, tz) for s in stations}
        for hr in range(24):
            f = fc.get(hr, {})
            o, used = {}, None
            for d, sid, _ in stations:  # nearest station with a wind reading this hour
                cand = obs_by.get(sid, {}).get((day, hr))
                if cand and cand.get("obs") is not None:
                    o, used = cand, (sid, d)
                    break
            rows.append([day, hr, spot["region"], spot["name"], used[0] if used else "",
                         r1(used[1]) if used and used[1] is not None else "",
                         r1(f.get("fc")), r1(f.get("fc_ecmwf")), r1(f.get("fc_gfs")), r1(f.get("fc_icon")),
                         r1(f.get("fc_gem")), r1(f.get("fc_gust")), f.get("fc_dir", ""),
                         r1(o.get("obs")), r1(o.get("obs_gust")), o.get("obs_dir", ""), r1(o.get("temp_c"))])
        print(f"{spot['name']}: {day}, station {stations[0][1] if stations else 'none'}")
        time.sleep(0.5)
    append(log_path, header, rows)

    ctx_rows = []
    ctx_path = os.path.join(DATA, "context_log.csv")
    ctx_done = set()
    if os.path.exists(ctx_path):
        with open(ctx_path) as f:
            ctx_done = {(r["date"], r["station"]) for r in csv.DictReader(f)}
    for sid in CONTEXT:
        tz = "Pacific/Honolulu" if sid.startswith("P") else "America/Los_Angeles"
        day = (now.astimezone(ZoneInfo(tz)) - timedelta(days=1)).date().isoformat()
        if (day, sid) in ctx_done:
            continue
        ob = nws_obs(sid, start, end, tz)
        for hr in range(24):
            o = ob.get((day, hr), {})
            ctx_rows.append([day, hr, sid, r1(o.get("pres_hpa")), r1(o.get("temp_c")), r1(o.get("obs")), o.get("obs_dir", "")])
    append(ctx_path, ["date", "hour", "station", "pressure_hpa", "temp_c", "wind_kn", "wind_dir"], ctx_rows)
    print(f"logged {len(rows)} spot-hours, {len(ctx_rows)} context-hours")


if __name__ == "__main__":
    main()
