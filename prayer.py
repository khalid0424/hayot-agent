"""Время намаза через Aladhan API (real-time). Кэш на день.

Локация универсальна: пользователь может задать ГОРОД (название) или
прислать ЛОКАЦИЮ (координаты) при первом /start, и поменять её в любой момент.
Настройки читаются из БД (settings), с откатом на значения из .env (config).
"""
import datetime as dt
import requests

import config
import database as db

_cache = {}  # day_iso -> {prayer: "HH:MM"} ; обнуляется при смене локации


def clear_cache():
    _cache.clear()


# ---------------- хранилище локации ----------------
def get_method():
    try:
        return int(db.get_setting("prayer_method", config.PRAYER_METHOD))
    except (TypeError, ValueError):
        return config.PRAYER_METHOD


def get_location():
    """Возвращает dict с тем, что задано:
    {"mode": "coords", "lat": .., "lon": .., "label": ".."}  или
    {"mode": "city", "city": "..", "country": "..", "label": ".."}"""
    lat = db.get_setting("prayer_lat")
    lon = db.get_setting("prayer_lon")
    if lat and lon:
        return {
            "mode": "coords",
            "lat": float(lat),
            "lon": float(lon),
            "label": db.get_setting("prayer_label", f"{float(lat):.3f}, {float(lon):.3f}"),
        }
    city = db.get_setting("prayer_city", config.PRAYER_CITY)
    country = db.get_setting("prayer_country", config.PRAYER_COUNTRY)
    return {"mode": "city", "city": city, "country": country,
            "label": db.get_setting("prayer_label", f"{city}, {country}")}


def location_label():
    return get_location().get("label", "")


def is_configured():
    """Локация задана пользователем (а не дефолт из .env)?"""
    return bool(db.get_setting("prayer_lat") or db.get_setting("prayer_city"))


def set_city(city, country="", label=None, method=None):
    db.set_setting("prayer_lat", "")
    db.set_setting("prayer_lon", "")
    db.set_setting("prayer_city", city)
    db.set_setting("prayer_country", country)
    db.set_setting("prayer_label", label or (f"{city}, {country}" if country else city))
    if method is not None:
        db.set_setting("prayer_method", method)
    clear_cache()


def set_coords(lat, lon, label=None, method=None):
    db.set_setting("prayer_lat", str(lat))
    db.set_setting("prayer_lon", str(lon))
    db.set_setting("prayer_label", label or f"{float(lat):.3f}, {float(lon):.3f}")
    if method is not None:
        db.set_setting("prayer_method", method)
    clear_cache()


# ---------------- запрос времени ----------------
def get_times(day=None):
    """Return dict {Fajr: 'HH:MM', ...} for the given date."""
    if day is None:
        day = dt.datetime.now(config.TZ).date()
    key = day.isoformat()
    if key in _cache:
        return _cache[key]

    loc = get_location()
    method = get_method()
    date_str = day.strftime("%d-%m-%Y")
    common = {"method": method}
    try:
        if loc["mode"] == "coords":
            url = f"https://api.aladhan.com/v1/timings/{date_str}"
            params = {"latitude": loc["lat"], "longitude": loc["lon"], **common}
        else:
            url = f"https://api.aladhan.com/v1/timingsByCity/{date_str}"
            params = {"city": loc["city"], "country": loc["country"], **common}
        r = requests.get(url, params=params, timeout=15)
        r.raise_for_status()
        timings = r.json()["data"]["timings"]
        times = {p: timings[p][:5] for p in config.PRAYERS}
        _cache[key] = times
        return times
    except Exception as e:
        # fallback: последний кэш или грубые статичные значения, чтобы бот не падал
        if _cache:
            return list(_cache.values())[-1]
        return {"Fajr": "03:30", "Dhuhr": "12:30", "Asr": "16:30",
                "Maghrib": "20:30", "Isha": "22:00", "_error": str(e)}


def next_prayer(now=None):
    """Return (prayer_name, datetime) of the next upcoming prayer today/tomorrow."""
    if now is None:
        now = dt.datetime.now(config.TZ)
    times = get_times(now.date())
    for p in config.PRAYERS:
        hh, mm = map(int, times[p].split(":"))
        t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if t > now:
            return p, t
    # all passed -> tomorrow fajr
    tomorrow = now.date() + dt.timedelta(days=1)
    times = get_times(tomorrow)
    hh, mm = map(int, times["Fajr"].split(":"))
    t = dt.datetime.combine(tomorrow, dt.time(hh, mm), tzinfo=config.TZ)
    return "Fajr", t


def format_times(day=None):
    times = get_times(day)
    lines = [f"🕌 *Время намаза ({location_label()}):*"]
    for p in config.PRAYERS:
        lines.append(f"  {config.PRAYER_TJ[p]} — `{times[p]}`")
    return "\n".join(lines)
