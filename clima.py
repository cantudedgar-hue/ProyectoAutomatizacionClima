import os, sys, requests
from datetime import datetime
from zoneinfo import ZoneInfo
import json
from pathlib import Path

STATE = Path("alerts_state.json")


LAT, LON = 25.67, -100.31  # Monterrey, cámbialo si quieres
TZ = "America/Monterrey"
TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
FRIO_MAX = float(os.environ.get("FRIO_MAX") or 8)  # umbral de frío (sensación, °C)

def get_forecast():
    r = requests.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": LAT, "longitude": LON, "timezone": TZ, "forecast_days": 2, "past_days": 1,
        "hourly": "temperature_2m,apparent_temperature,precipitation_probability,wind_gusts_10m,uv_index",
    }, timeout=20)
    r.raise_for_status()
    return r.json()["hourly"]

def send(msg):
    if not TOKEN:
        print(msg)  # modo prueba: sin token solo imprime
        return
    requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                  data={"chat_id": CHAT_ID, "text": msg}, timeout=20).raise_for_status()

def load_state():
    try:
        data = json.loads(STATE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    if isinstance(data, list):  # formato viejo: solo alertas
        data = {"alerts": data}
    data.setdefault("alerts", [])
    data.setdefault("last_daily", "")
    return data

def save_state(state):
    STATE.write_text(json.dumps(state, indent=1, sort_keys=True))

def now_index(h):
    stamp = datetime.now(ZoneInfo(TZ)).strftime("%Y-%m-%dT%H:00")
    return h["time"].index(stamp)

def day_shift(h):
    i = now_index(h)
    start = i - datetime.now(ZoneInfo(TZ)).hour  # 00:00 de hoy
    avg = lambda a, b: sum(h["temperature_2m"][a:b]) / 24
    hoy, ayer, manana = avg(start, start + 24), avg(start - 24, start), avg(start + 24, start + 48)
    notes = []
    if abs(hoy - ayer) >= 6:
        notes.append(f"🌡️ Hoy {'más frío' if hoy < ayer else 'más caliente'} que ayer ({hoy - ayer:+.0f}° de promedio)")
    if abs(manana - hoy) >= 6:
        notes.append(f"👀 Mañana {'más frío' if manana < hoy else 'más caliente'} que hoy ({manana - hoy:+.0f}°)")
    return notes

def daily(h):
    i = now_index(h)
    day = slice(i, i + 16)  # del momento actual a la noche
    t = h["apparent_temperature"][day]
    extra = "\n".join(day_shift(h))
    send(f"☀️ Clima de hoy\nSensación: {min(t):.0f}° a {max(t):.0f}°\n"
        f"Lluvia máx: {max(h['precipitation_probability'][day])}%\n"
        f"UV máx: {max(h['uv_index'][day]):.0f}" + (f"\n{extra}" if extra else ""))


def check(h):
    i = now_index(h)
    nxt = slice(i, i + 7)
    temps = h["temperature_2m"][nxt]
    app = h["apparent_temperature"][nxt]
    alerts = {}
    if temps[0] - temps[-1] >= 10:
        alerts["bajon"] = f"🌡️ Bajón fuerte: {temps[0]:.0f}° → {temps[-1]:.0f}° en 6 h"
    if max(app) >= 40:
        alerts["calor"] = f"🥵 Calor: sensación de {max(app):.0f}°"
    if min(app) <= FRIO_MAX:
        alerts["frio"] = f"🥶 Frío: sensación de {min(app):.0f}°"
    if max(h["precipitation_probability"][nxt]) >= 60:
        alerts["lluvia"] = "🌧️ Alta probabilidad de lluvia"
    if max(h["wind_gusts_10m"][nxt]) >= 50:
        alerts["viento"] = "💨 Rachas fuertes de viento"

    state = load_state()
    new = {k: v for k, v in alerts.items() if k not in set(state["alerts"])}
    if new:
        send("⚠️ Alerta de clima\n" + "\n".join(new.values()))
    state["alerts"] = sorted(alerts)
    save_state(state)  # después de send: si falla el envío, no se guarda

    now = datetime.now(ZoneInfo(TZ))
    hoy = now.strftime("%Y-%m-%d")
    if 7 <= now.hour < 20 and state["last_daily"] != hoy:
        daily(h)
        state["last_daily"] = hoy
        save_state(state)


if __name__ == "__main__":
    h = get_forecast()
    daily(h) if sys.argv[1] == "daily" else check(h)