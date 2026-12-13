import os
import json
import smtplib
from email.mime.text import MIMEText
import requests
from datetime import datetime

# ==========================================
# NASTAVENÍ E-MAILU (volitelné upozornění)
# ==========================================
EMAIL_SENDER = os.getenv("EMAIL_SENDER", "")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")
EMAIL_RECEIVER = os.getenv("EMAIL_RECEIVER", "")
RADAR_URL = os.getenv("RADAR_URL", "https://github.io")

ZERO_WIND_MS = 2.0        # Hranice pro "olej" / téměř nulový vítr (azurová barva)
MAX_UPPER_WIND_MS = 3.5   # Tvůj celkový strop horního větru v m/s (zelená barva)
MIN_CLOUD_BASE_AGL = 800  # Min. výška základen nad startem (m)
FORECAST_DAYS = 7         # 7denní výhled

PGWEB_URL = "http://" + "meteoweb.pgweb.cz/termika/"
API_URL = "https://" + "https://open-meteo.com"

# ==========================================
# EVROPSKÉ I ČESKÉ FAI OBLASTI
# ==========================================
SPOTS = [
    # Česko
    {"name": "Černá hora", "region": "CZ - Krkonoše", "lat": 50.6525, "lon": 15.7419, "elev": 1260, "pgweb": PGWEB_URL},
    {"name": "Kozákov", "region": "CZ - Český ráj", "lat": 50.5932, "lon": 15.2634, "elev": 741, "pgweb": PGWEB_URL},
    {"name": "Lysá hora (Krkonoše)", "region": "CZ - Krkonoše", "lat": 50.7512, "lon": 15.4947, "elev": 1104, "pgweb": PGWEB_URL},
    {"name": "Krupka", "region": "CZ - Krušné hory", "lat": 50.6964, "lon": 13.8769, "elev": 635, "pgweb": PGWEB_URL},
    {"name": "Litoměřicko (České středohoří)", "region": "CZ - Středohoří", "lat": 50.5335, "lon": 14.1319, "elev": 380, "pgweb": PGWEB_URL},
    {"name": "Všechov (naviják)", "region": "CZ - Jižní Čechy", "lat": 49.4383, "lon": 14.6215, "elev": 493, "pgweb": PGWEB_URL},
    {"name": "Velký Lopeník", "region": "CZ - Bílé Karpaty", "lat": 48.9152, "lon": 17.7824, "elev": 873, "pgweb": PGWEB_URL},
    # Slovensko
    {"name": "Straník", "region": "SK - Žilina", "lat": 49.2392, "lon": 18.8286, "elev": 769, "pgweb": ""},
    {"name": "Donovaly", "region": "SK - Nízké Tatry", "lat": 48.8781, "lon": 19.2253, "elev": 1360, "pgweb": ""},
    # Alpy & Evropa
    {"name": "Greifenburg (Emberger Alm)", "region": "AT - Korutany", "lat": 46.7744, "lon": 13.1517, "elev": 1780, "pgweb": ""},
    {"name": "Kössen (Unterberghorn)", "region": "AT - Tyrolsko", "lat": 47.6431, "lon": 12.4331, "elev": 1700, "pgweb": ""},
    {"name": "Stubai (Elfer)", "region": "AT - Tyrolsko", "lat": 47.1125, "lon": 11.3183, "elev": 1790, "pgweb": ""},
    {"name": "Bassano del Grappa", "region": "IT - Dolomity", "lat": 45.8294, "lon": 11.7736, "elev": 1200, "pgweb": ""},
    {"name": "Lijak", "region": "SI - Vipava", "lat": 45.9631, "lon": 13.7239, "elev": 590, "pgweb": ""},
]

FLATLAND_REF = {"lat": 50.4372, "lon": 15.3516}  # Jičín (kontrola závětrného stínu Krkonoš)
DAYS_CZ = ["Po", "Út", "St", "Čt", "Pá", "So", "Ne"]

def deg_to_dir(deg):
    dirs = ["S", "SV", "V", "JV", "J", "JZ", "Z", "SZ"]
    return dirs[round(deg / 45) % 8]

def fetch_forecast(lat, lon):
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": [
            "temperature_2m", "dew_point_2m", "precipitation", "cape",
            "wind_speed_850hPa", "wind_direction_850hPa", "wind_speed_800hPa",
        ],
        "wind_speed_unit": "ms",
        "forecast_days": FORECAST_DAYS,
        "timezone": "Europe/Prague",
    }
    r = requests.get(API_URL, params=params, timeout=15)
    r.raise_for_status()
    return r.json()["hourly"]

def calc_fai_score(wind, base_agl, cape, status, note, elev, max_spread):
    if status == "bad":
        return 0
    wind_pts = max(0, (MAX_UPPER_WIND_MS - wind) / MAX_UPPER_WIND_MS) * 45
    base_pts = min(35, max(0, (base_agl - 600) / 1400) * 35)
    cape_pts = 12 if 150 <= cape <= 650 else (6 if cape < 150 else 2)
    dry_bonus = 5 if max_spread >= 12 else 0
    terrain_bonus = 4 if elev < 600 else 0

    score = int(round(wind_pts + base_pts + cape_pts + dry_bonus + terrain_bonus))
    if "Úzký závětrný stín" in note:
        score = int(score * 0.65)
    return min(99, max(10, score))

def collect_data():
    flat_data = fetch_forecast(FLATLAND_REF["lat"], FLATLAND_REF["lon"])
    days_meta = []
    spots_output = []

    for spot in SPOTS:
        data = fetch_forecast(spot["lat"], spot["lon"])
        spot_days = []

        for day_idx in range(FORECAST_DAYS):
            start_h = day_idx * 24 + 11
            end_h = day_idx * 24 + 17

            date_str = data["time"][start_h].split("T")[0]
            dt = datetime.strptime(date_str, "%Y-%m-%d")
            day_label = f"{DAYS_CZ[dt.weekday()]} {dt.strftime('%d.%m.')}"
            confidence = max(45, 95 - day_idx * 8)

            if len(days_meta) < FORECAST_DAYS:
                days_meta.append({"idx": day_idx, "label": day_label, "conf": confidence})

            w850 = sum(data["wind_speed_850hPa"][start_h:end_h]) / 6
            w800 = sum(data["wind_speed_800hPa"][start_h:end_h]) / 6
            max_wind = round(max(w850, w800), 1)
            avg_dir = deg_to_dir(sum(data["wind_direction_850hPa"][start_h:end_h]) / 6)

            flat_wind = max(
                sum(flat_data["wind_speed_850hPa"][start_h:end_h]) / 6,
                sum(flat_data["wind_speed_800hPa"][start_h:end_h]) / 6,
            )

            spreads = [t - td for t, td in zip(data["temperature_2m"][start_h:end_h], data["dew_point_2m"][start_h:end_h])]
            max_spread = max(spreads)
            base_msl = int(spot["elev"] + 125 * max_spread)
            base_agl = base_msl - spot["elev"]
            precip = sum(data["precipitation"][start_h:end_h])
            max_cape = max(data["cape"][start_h:end_h])

            note = ""
            status = "bad"
            is_zero_wind = False

            if max_wind <= MAX_UPPER_WIND_MS and precip < 0.2 and base_agl >= MIN_CLOUD_BASE_AGL and max_cape < 1200:
                if max_wind <= ZERO_WIND_MS:
                    status = "cyan"
                    is_zero_wind = True
                else:
                    status = "green"

                if spot["name"] == "Kozákov" and avg_dir in ["SV", "S"] and flat_wind > MAX_UPPER_WIND_MS:
                    status = "yellow"
                    is_zero_wind = False
                    note = f"⚠️ Úzký závětrný stín (v rovině {round(flat_wind, 1)} m/s)"
                elif spot["name"] == "Černá hora" and avg_dir in ["S", "SZ"]:
                    note = "✨ Parádní okno v závětří hřebene na dlouhý let"
                elif max_cape >= 800:
                    status = "yellow"
                    note = "⚠️ Riziko odpoledních přeháněk"

            score = calc_fai_score(max_wind, base_agl, max_cape, status, note, spot["elev"], max_spread)

            spot_days.append({
                "status": status,
                "zero_wind": is_zero_wind,
                "score": score,
                "is_best": False,
                "wind": max_wind,
                "dir": avg_dir,
                "base": base_msl,
                "note": note,
            })

        spots_output.append({
            "name": spot["name"],
            "region": spot["region"],
            "lat": spot["lat"],
            "lon": spot["lon"],
            "pgweb": spot.get("pgweb", ""),
            "days": spot_days,
        })

    for day_idx in range(FORECAST_DAYS):
        best_score = 0
        best_spot = None
        for s in spots_output:
            if s["days"][day_idx]["score"] > best_score:
                best_score = s["days"][day_idx]["score"]
                best_spot = s
        if best_spot and best_score > 0:
            best_spot["days"][day_idx]["is_best"] = True

    return {"updated": datetime.now().strftime("%d.%m.%Y %H:%M"), "days": days_meta, "spots": spots_output}

def generate_html(radar_data):
    json_payload = json.dumps(radar_data, ensure_ascii=False)
    leaflet_css = "https://" + "https://unpkg.com"
    leaflet_js = "https://" + "https://unpkg.com"
    tile_url = "https://" + "{s}about:sanitized{z}/{x}/{y}{r}.png"
    windy_base = "https://" + "https://windy.com"
    flyxc_base = "https://" + "flyxc.app/?p="

    html = f"""<!DOCTYPE html>
<html lang="cs">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Evropský FAI Radar</title>
  <link rel="stylesheet" href="{leaflet_css}" />
  <style>
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #f8fafc; }}
    header {{ padding: 12px 18px; background: #1e293b; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; border-bottom: 1px solid #334155; }}
    h1 {{ margin: 0; font-size: 1.15rem; }}
    .legend {{ font-size: 0.78rem; color: #cbd5e1; margin-top: 3px; }}
    .tabs {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .tab {{ padding: 7px 11px; border-radius: 8px; border: 1px solid #475569; background: #0f172a; color: #cbd5e1; cursor: pointer; font-weight: 600; font-size: 0.85rem; }}
    .tab.active {{ background: #10b981; color: #064e3b; border-color: #10b981; }}
    #banner {{ background: #064e3b; color: #a7f3d0; padding: 8px 18px; font-size: 0.9rem; border-bottom: 1px solid #047857; display: none; }}
    #map {{ height: calc(100vh - 118px); width: 100%; }}
    .popup-btn {{ display: inline-block; margin-top: 8px; margin-right: 5px; padding: 5px 9px; background: #2563eb; color: #fff; text-decoration: none; border-radius: 5px; font-size: 0.8rem; font-weight: 500; }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>🪂 Evropský FAI Radar</h1>
      <div class="legend">💎 ≤ 2,0 m/s (olej) &nbsp;|&nbsp; 🟢 2,1–3,5 m/s &nbsp;|&nbsp; 🟡 Pozor (stín/přeháňky) &nbsp;|&nbsp; <span style="color:#94a3b8;">Akt.: {radar_data['updated']}</span></div>
    </div>
