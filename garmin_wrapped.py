#!/usr/bin/env python3
"""Garmin Wrapped: baut den interaktiven Jahresrückblick als einzelne HTML-Datei.

Datenquelle: offizielle Garmin Personal API (Paket "garmin-connect-personal-api-python").

Benutzung:
    pip install garmin-connect-personal-api-python pandas numpy fitdecode
    export GARMIN_PERSONAL_API_KEY='...'        # oder Datei ~/.config/garmin/connect-personal-api-key
    python garmin_wrapped.py --year 2026 --name "Vorname Nachname"

Wichtige Optionen:
    --language de|en   Sprache des Berichts (Standard: de)
    --probe            holt je einen Beispieldatensatz und zeigt die Feldnamen (zur Fehlersuche)
    --offline          nutzt nur den lokalen Cache, keine API-Aufrufe
    --refresh          ignoriert den Cache und lädt alles neu
    --plan-start/-end  optionale Trainingsplan-Phase (YYYY-MM-DD) für den Vergleich "Plan gegen frei"

Die Rohdaten landen als JSON im Cache-Ordner (Standard: ./garmin_cache). Auswertung,
Diagramme und Texte lassen sich damit beliebig oft neu erzeugen, ohne die API erneut zu fragen.
Fehlende Metriken werden still ausgelassen; am Ende steht, welche Abschnitte gefüllt wurden.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "wrapped_template.html"

# ----------------------------------------------------------------------------------------
# Hilfsfunktionen
# ----------------------------------------------------------------------------------------
LANG = "de"
_MONTHS = {"de": ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"],
           "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]}
_MON_S = {"de": ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"],
          "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]}
_WD_L = {"de": ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"],
         "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]}
MONTHS, MON_S, WD_L = _MONTHS["de"], _MON_S["de"], _WD_L["de"]
# Interne Sportgruppen-Schlüssel bleiben deutsch, angezeigt werden sie über disp()
GRP_LABEL = {"running": "Laufen", "golf": "Golf", "strength_training": "Kraft", "walking": "Gehen", "hiking": "Wandern",
             "gravel_cycling": "Rad", "swimming": "Schwimmen", "yoga": "Yoga", "rowing": "Rudern", "winter": "Wintersport",
             "racket": "Racket", "cardio": "Cardio", "other": "Sonstige"}
GRP_ADJ = {"Laufen": "Läufer", "Golf": "Fairway", "Kraft": "Eisen", "Gehen": "Spazier", "Wandern": "Gipfel", "Rad": "Pedal", "Schwimmen": "Wasser",
           "Yoga": "Zen", "Rudern": "Riemen", "Wintersport": "Schnee", "Racket": "Schläger", "Cardio": "Ausdauer", "Sonstige": "Allround"}
DISP_EN = {"Laufen": "Running", "Golf": "Golf", "Kraft": "Strength", "Gehen": "Walking", "Wandern": "Hiking", "Rad": "Cycling", "Schwimmen": "Swimming",
           "Yoga": "Yoga", "Rudern": "Rowing", "Wintersport": "Snowsports", "Racket": "Racket", "Cardio": "Cardio", "Sonstige": "Other"}
NOUN_DE = {"Laufen": "Läufer", "Golf": "Golfer", "Kraft": "Kraftsportler", "Gehen": "Geher", "Wandern": "Wanderer", "Rad": "Radler", "Schwimmen": "Schwimmer",
           "Yoga": "Yogi", "Rudern": "Ruderer", "Wintersport": "Wintersportler", "Racket": "Schlägerspieler", "Cardio": "Ausdauersportler", "Sonstige": "Allrounder"}
NOUN_EN = {"Laufen": "Runner", "Golf": "Golfer", "Kraft": "Lifter", "Gehen": "Walker", "Wandern": "Hiker", "Rad": "Cyclist", "Schwimmen": "Swimmer",
           "Yoga": "Yogi", "Rudern": "Rower", "Wintersport": "Winter Athlete", "Racket": "Racket Player", "Cardio": "Cardio Fan", "Sonstige": "Allrounder"}
SPORT_COL = {"Laufen": "#5b9bff", "Golf": "#a78bfa", "Gehen": "#2dd4bf", "Wandern": "#a9c9ff", "Kraft": "#6d4fd8", "Rad": "#17a392", "Schwimmen": "#38bdf8",
             "Yoga": "#f472b6", "Rudern": "#fb923c", "Wintersport": "#e2e8f0", "Racket": "#facc15", "Cardio": "#f87171", "Sonstige": "#6a6a6a"}
MIN_RUNS = 3  # ab so vielen Läufen ab 5 km erscheinen die Lauf-Auswertungen


def set_language(lang: str):
    global LANG, MONTHS, MON_S, WD_L
    LANG = lang
    MONTHS, MON_S, WD_L = _MONTHS[lang], _MON_S[lang], _WD_L[lang]


def _(de, en):
    """Wählt den Text passend zur Berichtssprache."""
    return de if LANG == "de" else en


def disp(g):
    return g if LANG == "de" else DISP_EN.get(g, g)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def nf(x, d=0):
    """Zahlenformat je Sprache: 1.234,5 (de) oder 1,234.5 (en)."""
    s = f"{x:,.{d}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") if LANG == "de" else s


def pace_s(p):
    m = int(p)
    s = int(round((p - m) * 60))
    if s == 60:
        m, s = m + 1, 0
    return f"{m}:{s:02d}"


def dstr(d):
    d = pd.Timestamp(d)
    return f"{d.day}. {MON_S[d.month - 1]}" if LANG == "de" else f"{MON_S[d.month - 1]} {d.day}"


def hms(sec):
    sec = int(round(sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def deep_find(obj, names, depth=0):
    """Sucht rekursiv den ersten Wert unter einem der Schlüsselnamen (Groß/Kleinschreibung egal)."""
    if depth > 6 or obj is None:
        return None
    names_l = [n.lower() for n in names]
    if isinstance(obj, dict):
        low = {k.lower(): k for k in obj}
        for n in names_l:
            if n in low and obj[low[n]] is not None and not isinstance(obj[low[n]], (dict, list)):
                return obj[low[n]]
        for v in obj.values():
            r = deep_find(v, names, depth + 1)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj[:50]:
            r = deep_find(v, names, depth + 1)
            if r is not None:
                return r
    return None


def num(x):
    try:
        v = float(x)
        return None if math.isnan(v) else v
    except (TypeError, ValueError):
        return None


def chunks(start: dt.date, end: dt.date, days: int):
    cur = start
    while cur <= end:
        nxt = min(cur + dt.timedelta(days=days - 1), end)
        yield cur, nxt
        cur = nxt + dt.timedelta(days=1)


def norm_type(key: str) -> str:
    k = (key or "").lower()
    if "running" in k or k in ("run", "track_running"):
        return "running"
    if k == "golf":
        return "golf"
    if "strength" in k:
        return "strength_training"
    if k in ("walking", "casual_walking", "speed_walking"):
        return "walking"
    if k in ("hiking", "mountaineering"):
        return "hiking"
    if "cycling" in k or "biking" in k or "ride" in k:
        return "gravel_cycling"
    if "swim" in k:
        return "swimming"
    if "yoga" in k or "pilates" in k or "stretch" in k:
        return "yoga"
    if "rowing" in k:
        return "rowing"
    if "ski" in k or "snowboard" in k or "snowshoe" in k:
        return "winter"
    if any(w in k for w in ("tennis", "padel", "squash", "badminton", "pickleball", "racquet")):
        return "racket"
    if any(w in k for w in ("elliptical", "cardio", "stair", "hiit", "fitness_equipment")):
        return "cardio"
    return "other"


# ----------------------------------------------------------------------------------------
# Datenabruf (offizielle Personal API) mit JSON-Cache
# ----------------------------------------------------------------------------------------
class Source:
    def __init__(self, cache: Path, client=None, refresh=False, delay=0.2):
        self.cache, self.client, self.refresh, self.delay = cache, client, refresh, delay
        cache.mkdir(parents=True, exist_ok=True)
        self.errors: dict[str, int] = {}

    def cached(self, key: str, fn):
        f = self.cache / (re.sub(r"[^\w.-]", "_", key) + ".json")
        if f.exists() and not self.refresh:
            return json.loads(f.read_text())
        if self.client is None:
            return None
        try:
            data = fn()
            time.sleep(self.delay)
        except Exception as e:  # noqa: BLE001 - jede API-Störung soll nur den Abschnitt überspringen
            kind = key.split(":")[0]
            self.errors[kind] = self.errors.get(kind, 0) + 1
            if self.errors[kind] <= 2:
                log(f"  Hinweis: {key} nicht abrufbar ({type(e).__name__}: {str(e)[:120]})")
            return None
        f.write_text(json.dumps(data, ensure_ascii=False))
        return data

    def broken(self, kind, limit=3):
        return self.errors.get(kind, 0) >= limit


def make_client():
    from garmin_personal_api import GarminPersonalApiClient, PersonalApiAuthenticator, resolve_api_key
    key = resolve_api_key()
    with PersonalApiAuthenticator() as auth:
        token = auth.obtain_token(key)
    return GarminPersonalApiClient(token.access_token), auth, key


def fit_laps(client, aid):
    """Liest die Runden aus der Original-FIT-Datei (die Personal API hat keinen Splits-Endpunkt)."""
    import io
    import zipfile
    try:
        import fitdecode
    except ImportError as e:  # noqa: BLE001
        raise RuntimeError("Paket fitdecode fehlt: pip install fitdecode") from e
    z = zipfile.ZipFile(io.BytesIO(client.download_activity(aid)))
    names = [n for n in z.namelist() if n.lower().endswith(".fit")]
    if not names:
        raise RuntimeError("keine FIT-Datei im ZIP")
    laps = []
    with fitdecode.FitReader(io.BytesIO(z.read(names[0]))) as fr:
        for frame in fr:
            if isinstance(frame, fitdecode.FitDataMessage) and frame.name == "lap":
                f = {x.name: x.value for x in frame.fields}
                dist = num(f.get("total_distance"))
                dur = num(f.get("total_timer_time")) or num(f.get("total_elapsed_time"))
                hr = num(f.get("avg_heart_rate"))
                if dist and dur and hr:
                    laps.append({"distance": dist, "duration": dur, "averageHR": hr})
    return {"lapDTOs": laps}


def fetch_all(src: Source, year: int, end: dt.date, args) -> dict:
    c = src.client
    start = dt.date(year, 1, 1)
    raw: dict = {}

    # --- Aktivitäten ---
    log("Aktivitäten ...")
    acts, page = [], 0
    while True:
        part = src.cached(f"activities:{year}:{page}", lambda: c.search_activities(
            start=page * 100, limit=100, start_date=start.isoformat(), end_date=end.isoformat()))
        if not part:
            break
        acts += part
        if len(part) < 100:
            break
        page += 1
    raw["activities"] = acts
    log(f"  {len(acts)} Aktivitäten")

    # --- Training Effect / Last: zuerst aus der Liste, sonst aus den Details der Läufe ---
    runs = [a for a in acts if norm_type((a.get("activityType") or {}).get("typeKey")) == "running"]
    list_has_te = any(a.get("aerobicTrainingEffect") is not None for a in acts)
    if not list_has_te and c is not None:
        log("Training Effect aus Aktivitätsdetails ...")
        for a in acts:
            d = src.cached(f"detail:{a['activityId']}", lambda: c.get_activity(a["activityId"]))
            if d:
                s = d.get("summaryDTO") or {}
                a["aerobicTrainingEffect"] = s.get("trainingEffect")
                a["anaerobicTrainingEffect"] = s.get("anaerobicTrainingEffect")
                a["activityTrainingLoad"] = s.get("activityTrainingLoad")
                a["trainingEffectLabel"] = s.get("trainingEffectLabel")
            if src.broken("detail"):
                break

    # --- Zeit in Herzfrequenzzonen je Lauf ---
    log("Herzfrequenzzonen je Lauf ...")
    zones = {}
    for a in runs:
        aid = a["activityId"]
        listed = [a.get(f"hrTimeInZone_{i}") for i in range(1, 6)]
        if all(v is not None for v in listed):
            zones[aid] = [float(v) for v in listed]
            continue
        if src.broken("zones") or c is None and not (src.cache / f"zones_{aid}.json").exists():
            continue
        z = src.cached(f"zones:{aid}", lambda: c.get(f"/activity-service/activity/{aid}/hrTimeInZones"))
        if isinstance(z, list) and z:
            by = {int(i.get("zoneNumber", 0)): num(i.get("secsInZone")) or 0 for i in z}
            zones[aid] = [by.get(i, 0.0) for i in range(1, 6)]
    raw["zones"] = zones

    # --- Rundendaten für Cardiac Drift (nur längere Läufe, begrenzte Anzahl) ---
    log("Rundendaten für Cardiac Drift ...")
    cands = [a for a in runs if (a.get("distance") or 0) >= args.drift_min_km * 1000]
    if len(cands) > args.drift_max:
        idx = np.linspace(0, len(cands) - 1, args.drift_max).round().astype(int)
        cands = [cands[i] for i in sorted(set(idx))]
    splits = {}
    for a in cands:
        aid = a["activityId"]
        if src.broken("splits"):
            break
        s = src.cached(f"fitlaps:{aid}", lambda: fit_laps(c, aid))
        if s:
            splits[aid] = s
    raw["splits"] = splits

    # --- Schlaf ---
    log("Schlaf ...")
    sleep = []
    for a_, b_ in chunks(start, end, 31):
        part = src.cached(f"sleep:{a_}", lambda: c.get_daily_sleep_summaries(a_, b_))
        sleep += part or []
    if sleep and all(deep_find(s, ["overallScore", "overall_score", "sleepScore", "value"]) is None for s in sleep[:10]):
        log("  Schlafscore fehlt in den Zusammenfassungen, hole Einzelnächte ...")
        full = []
        for s in sleep:
            day = s.get("calendarDate")
            d = src.cached(f"sleepday:{day}", lambda: c.get_daily_sleep(day)) if day else None
            full.append(d or s)
        sleep = full
    raw["sleep"] = sleep

    hrv = []
    for a_, b_ in chunks(start, end, 28):
        part = src.cached(f"hrv:{a_}", lambda: c.get_daily_hrv_summaries(a_, b_))
        hrv.append(part)
    raw["hrv"] = hrv

    # --- Body Battery, Stress ---
    log("Body Battery und Stress ...")
    bb = []
    for a_, b_ in chunks(start, end, 31):
        bb += src.cached(f"bb:{a_}", lambda: c.get_daily_body_battery(a_, b_)) or []
    raw["bb"] = bb
    st = []
    for a_, b_ in chunks(start, end, 28):
        st += src.cached(f"stress:{a_}", lambda: c.get_daily_stress(a_, b_)) or []
    raw["stress"] = st

    # --- VO2max, Fitness-Alter ---
    log("VO2max und Fitness-Alter ...")
    raw["vo2"] = src.cached(f"vo2:{year}", lambda: c.get(f"/metrics-service/metrics/maxmet/daily/{start}/{end}"))
    raw["fitness_age"] = src.cached(f"fitnessage:{end}", lambda: c.get_fitness_age(end))
    return raw


# ----------------------------------------------------------------------------------------
# Auswertung
# ----------------------------------------------------------------------------------------
def build_frames(raw: dict, year: int):
    rows = []
    for a in raw["activities"]:
        t = norm_type((a.get("activityType") or {}).get("typeKey"))
        st = pd.to_datetime(a.get("startTimeLocal"), errors="coerce")
        if pd.isna(st):
            continue
        z = raw["zones"].get(str(a["activityId"])) or raw["zones"].get(a["activityId"])
        rows.append(dict(id=a["activityId"], start=st, type=t, dist_m=num(a.get("distance")) or 0.0, dur_s=num(a.get("duration")) or 0.0,
                         cal=num(a.get("calories")) or 0.0, avg_hr=num(a.get("averageHR")), max_hr=num(a.get("maxHR")),
                         elev=num(a.get("elevationGain")) or 0.0, ae=num(a.get("aerobicTrainingEffect")), an=num(a.get("anaerobicTrainingEffect")),
                         load=num(a.get("activityTrainingLoad")), label=a.get("trainingEffectLabel"),
                         z=z))
    a = pd.DataFrame(rows).sort_values("start").reset_index(drop=True)
    a = a[a.start.dt.year == year].reset_index(drop=True)
    a["date"] = a.start.dt.normalize()
    a["month"] = a.start.dt.month
    a["hour"] = a.start.dt.hour
    a["wd"] = a.start.dt.day_of_week
    a["km"] = a.dist_m / 1000
    a["mins"] = a.dur_s / 60
    a["grp"] = a.type.map(GRP_LABEL)

    # Schlaf
    srows = {}
    for s in raw["sleep"]:
        d = s.get("calendarDate") or deep_find(s, ["calendarDate"])
        sec = num(deep_find(s, ["sleepTimeSeconds"]))
        if not d or not sec:
            continue
        score = num(deep_find(s, ["overallScore", "overall_score", "sleepScore"]))
        if score is None:
            ov = ((s.get("sleepScores") or {}).get("overall") or {})
            score = num(ov.get("value")) if isinstance(ov, dict) else None
        srows[d] = dict(date=pd.Timestamp(d), hours=sec / 3600, score=score,
                        rhr=num(deep_find(s, ["restingHeartRate", "restingHeartRateValue", "avgHeartRate"])) if deep_find(s, ["restingHeartRate", "restingHeartRateValue"]) is not None else None,
                        sstress=num(deep_find(s, ["avgSleepStress", "averageSleepStress"])), hrv=None)
    for part in raw["hrv"]:
        for h in (part or {}).get("hrvSummaries", []) if isinstance(part, dict) else (part or []):
            d = h.get("calendarDate")
            v = num(h.get("lastNightAvg") or deep_find(h, ["lastNightAvg"]))
            if d in srows and v:
                srows[d]["hrv"] = v
    sl = pd.DataFrame(list(srows.values())) if srows else pd.DataFrame(columns=["date", "hours", "score", "rhr", "sstress", "hrv"])
    if len(sl):
        sl = sl[sl.date.dt.year == year].sort_values("date").reset_index(drop=True)
    if len(sl):
        sl["month"] = sl.date.dt.month

    # Body Battery (Aufladung je Tag)
    brows = []
    for b in raw["bb"]:
        d, ch = b.get("date") or b.get("calendarDate"), num(b.get("charged"))
        if d and ch is not None:
            brows.append(dict(date=pd.Timestamp(d), charged=ch, drained=num(b.get("drained"))))
    bb = pd.DataFrame(brows)

    # Stress (Tageswerte)
    strows = []
    for s in raw["stress"]:
        d = s.get("calendarDate")
        v = num(deep_find(s.get("values", s), ["overallStressLevel", "avgStressLevel", "averageStressLevel", "stressLevel"]))
        if d and v is not None and v > 0:
            strows.append(dict(date=pd.Timestamp(d), stress=v))
    stress = pd.DataFrame(strows)
    return a, sl, bb, stress


def drift_runs(raw: dict, a: pd.DataFrame, plan):
    out = []
    byid = {int(r.id): r for r in a.itertuples()}
    for aid, s in raw["splits"].items():
        r = byid.get(int(aid))
        laps = (s.get("lapDTOs") or s.get("laps") or []) if isinstance(s, dict) else []
        L = []
        for lap in laps:
            dist = num(lap.get("distance") if lap.get("distance") is not None else lap.get("distance_meters"))
            dur = num(lap.get("duration") if lap.get("duration") is not None else lap.get("duration_seconds"))
            hr = num(lap.get("averageHR") if lap.get("averageHR") is not None else lap.get("avg_hr_bpm"))
            if dist and dur and hr:
                L.append((dist, dur, hr))
        if r is None or len(L) < 5:
            continue
        L = L[1:]  # erster Abschnitt = Einlaufen
        total = sum(x[1] for x in L)
        half, acc, h1, h2 = total / 2, 0.0, [], []
        for dist, dur, hr in L:
            first = min(dur, max(0.0, half - acc))
            second = dur - first
            if first > 0:
                h1.append((dist * first / dur, first, hr))
            if second > 0:
                h2.append((dist * second / dur, second, hr))
            acc += dur

        def ef(h):
            dd, tt = sum(x[0] for x in h), sum(x[1] for x in h)
            hr = sum(x[2] * x[1] for x in h) / tt
            return (dd / tt * 60) / hr, 1000 / (dd / tt) / 60, hr

        e1, p1, hr1 = ef(h1)
        e2, p2, hr2 = ef(h2)
        drift = (e1 - e2) / e1 * 100
        progressive = p2 < p1 * 0.95  # zweite Hälfte deutlich schneller: kein Drift im eigentlichen Sinn
        d0 = r.start
        in_plan = bool(plan and plan[0] <= d0.normalize() <= plan[1])
        sub = _("im Plan", "in plan") if in_plan else (_("frei, gesteigert", "free, progressive") if progressive else _("frei gelaufen", "free run"))
        km_s = nf(r.km, 1)
        km_s = km_s[:-2] if km_s.endswith(",0") else km_s
        out.append(dict(label=f"{dstr(d0)}, {km_s} km", sub=sub,
                        note=1 if progressive else None, drift=round(drift, 1), pace1=pace_s(p1), pace2=pace_s(p2),
                        hr1=round(hr1, 1), hr2=round(hr2, 1), date=str(d0.date())))
    return sorted(out, key=lambda x: x["date"])


def streaks(days):
    best = (0, None, None, 0)
    cs, n = days[0], 1
    for i in range(1, len(days)):
        if (days[i] - days[i - 1]).days <= 3:
            n += 1
        else:
            span = (days[i - 1] - cs).days + 1
            if span > best[0]:
                best = (span, cs, days[i - 1], n)
            cs, n = days[i], 1
    span = (days[-1] - cs).days + 1
    if span > best[0]:
        best = (span, cs, days[-1], n)
    bs, cs2 = (1, days[0], days[0]), days[0]
    for i in range(1, len(days)):
        if (days[i] - days[i - 1]).days != 1:
            if (days[i - 1] - cs2).days + 1 > bs[0]:
                bs = ((days[i - 1] - cs2).days + 1, cs2, days[i - 1])
            cs2 = days[i]
    if (days[-1] - cs2).days + 1 > bs[0]:
        bs = ((days[-1] - cs2).days + 1, cs2, days[-1])
    return best, bs


def analyse(raw, year, end, plan):
    a, sl, bb, stress = build_frames(raw, year)
    M: dict = {"year": year, "end": str(end)}
    D: dict = {"year": year, "end": str(end), "lang": LANG}
    M["n"], M["days"] = len(a), int(a.date.nunique())
    M["km"], M["hours"] = a.km.sum(), a.dur_s.sum() / 3600
    M["elev"], M["kcal"] = int(a.elev.sum()), int(a.cal.sum())
    D["acts"] = [[s.strftime("%Y-%m-%d"), int(s.hour), int(s.weekday()), t, round(m, 1), round(k, 2), int(c), int(h or 0), int(mh or 0), int(e)]
                 for s, t, m, k, c, h, mh, e in zip(a.start, a.type, a.mins, a.km, a.cal, a.avg_hr, a.max_hr, a.elev)]

    # Gruppen
    g = a.groupby("grp").agg(n=("grp", "size"), h=("dur_s", lambda s: s.sum() / 3600), km=("km", "sum"), elev=("elev", "sum"))
    M["g"] = g
    M["top_n"], M["top_h"] = g.n.idxmax(), g.h.idxmax()

    r = a[a.type == "running"].copy()
    r = r[(r.dist_m > 0) & r.avg_hr.notna() & (r.avg_hr > 0)]
    r["pace"] = r.mins / r.km
    r["eff"] = (r.dist_m / r.mins) / r.avg_hr
    rr = r[r.km >= 5].copy()
    rr["q"] = (rr.month - 1) // 3 + 1
    M["runs"], M["rr"] = r, rr
    M["run_km"] = r.km.sum()

    M["has_runs"] = D["runs"] = bool(len(rr) >= MIN_RUNS)
    D["quarters"] = [dict(q=int(q), n=len(x), pace=round(x.pace.mean(), 2), hr=round(x.avg_hr.mean(), 1), eff=round(x.eff.mean(), 3)) for q, x in rr.groupby("q")]
    easy = rr[(rr.avg_hr >= 140) & (rr.avg_hr <= 155)]
    D["easy"] = [dict(q=int(q), n=len(x), pace=round(x.pace.mean(), 2), hr=round(x.avg_hr.mean(), 1)) for q, x in easy.groupby("q")]
    M["plan"] = plan
    D["plan"] = [str(plan[0].date()), str(plan[1].date())] if plan else None

    # Tageszeit
    def bucket(h):
        return _("Morgens (<11)", "Morning (<11)") if h < 11 else (_("Mittags (11-15)", "Midday (11-15)") if h < 15 else (_("Nachmittags (15-18)", "Afternoon (15-18)") if h < 18 else _("Abends (18+)", "Evening (18+)")))

    rr["bucket"] = rr.hour.map(bucket)
    a["bucket"] = a.hour.map(bucket)
    D["bucket"] = [dict(bucket=i, n=len(x), eff=round(x.eff.mean(), 3), pace=round(x.pace.mean(), 2), hr=round(x.avg_hr.mean(), 1)) for i, x in rr.groupby("bucket")]
    M["bucket_all"] = a.bucket.value_counts().to_dict()

    # Wochentage / Wochenende
    wd = a.groupby("wd").agg(n=("wd", "size"), h=("dur_s", lambda s: s.sum() / 3600)).reindex(range(7), fill_value=0)
    M["wd"] = wd
    M["we_n"] = round((a.wd >= 5).mean() * 100)
    M["we_h"] = round(a[a.wd >= 5].dur_s.sum() / a.dur_s.sum() * 100)
    blocks = [(5, 9), (9, 12), (12, 15), (15, 18), (18, 22), (22, 29)]
    hm = np.zeros((7, len(blocks)), dtype=int)
    for _i, x in a.iterrows():
        h = x.hour if x.hour >= 5 else x.hour + 24
        for j, (lo, hi) in enumerate(blocks):
            if lo <= h < hi:
                hm[x.wd, j] += 1
    M["hm"], M["hm_blocks"] = hm, ["5–9", "9–12", "12–15", "15–18", "18–22", "22–5"]

    # Konstanz
    days = sorted(a.date.unique())
    days = [pd.Timestamp(d) for d in days]
    gaps = sorted([(d0, d1, (d1 - d0).days) for d0, d1 in zip(days[:-1], days[1:])], key=lambda t: -t[2])[:5]
    best, consec = streaks(days)
    M["gaps"], M["streak"], M["consec"] = gaps, best, consec
    cand = [(x.dur_s.sum(), gn) for gn, x in a.groupby("grp") if gn not in ("Laufen", "Sonstige") and len(x) >= 5]
    M["focus"] = [gn for _h, gn in sorted(cand, reverse=True)[:2]]
    M["focus_main"] = bool(M["focus"]) and M["focus"][0] in (M["top_n"], M["top_h"])
    wk = a.set_index("start").resample("W-MON", label="left", closed="left")["type"].size()
    M["weeks_act"], M["weeks_tot"] = int((wk > 0).sum()), int(len(wk))
    M["wk_run_best"] = r.set_index("start").resample("W-MON", label="left", closed="left")["km"].sum().max() if len(r) else None

    # Monatliche Härte
    r["hard"] = r.avg_hr >= 160
    mh = r.groupby("month").agg(hard=("hard", "mean"), n=("hard", "size"))
    M["hard_m"] = mh
    M["hard_share"] = r.hard.mean() * 100 if len(r) else None

    # Training Effect / Last
    te = a[a.ae.notna()].copy()
    if len(te):
        tm = te.groupby("month").agg(n=("id", "size"), load=("load", "sum"), ae=("ae", "mean"), an=("an", "mean"))
        D["tem"] = [dict(m=int(m), n=int(x.n), load=round(float(x.load or 0), 1), ae=round(float(x.ae), 1), an=round(float(x.an or 0), 1)) for m, x in tm.iterrows()]
        M["te"] = te
    else:
        D["tem"] = []

    # Zonen
    zr = a[(a.type == "running") & a.z.notna()].copy()
    if len(zr):
        zr["q"] = (zr.month - 1) // 3 + 1
        Z = np.array([x for x in zr.z], dtype=float)
        zr["tot"] = Z.sum(axis=1)
        zr = zr[zr.tot > 0]
        Z = np.array([x for x in zr.z], dtype=float)

        def pct(arr):
            t = arr.sum(axis=0)
            return [round(float(v), 1) for v in t / t.sum() * 100]

        D["zq"] = [dict(q=int(q), n=int(len(x)), p=pct(np.array([z for z in x.z], dtype=float))) for q, x in zr.groupby("q")]
        D["zt"] = dict(n=int(len(zr)), h=round(float(Z.sum() / 3600), 1), p=pct(Z))
        M["z_easy_runs"] = int(((Z[:, 0] + Z[:, 1]) / Z.sum(axis=1) >= 0.5).sum())
        M["z_hard_runs"] = int(((Z[:, 2:].sum(axis=1)) / Z.sum(axis=1) >= 0.8).sum())
        M["z_n"] = len(zr)
    else:
        D["zq"], D["zt"] = [], {}

    # Cardiac Drift
    D["drift"] = drift_runs(raw, a, plan)

    # VO2max
    vo = []
    for it in raw.get("vo2") or []:
        gen = (it.get("generic") or {}) if isinstance(it, dict) else {}
        v = num(gen.get("vo2MaxPreciseValue") or gen.get("vo2MaxValue"))
        d = gen.get("calendarDate")
        if v and d:
            vo.append([d, round(v, 1)])
    vo.sort()
    if len(vo) > 24:  # ausdünnen: je Monat erster und letzter Wert
        keep, seen = [], {}
        for d, v in vo:
            seen.setdefault(d[:7], []).append([d, v])
        for m_, lst in seen.items():
            keep += [lst[0]] + ([lst[-1]] if len(lst) > 1 else [])
        vo = keep
    D["vo2"] = vo
    M["vo2"] = vo

    # Fitness-Alter
    fa = raw.get("fitness_age")
    fa = fa[0] if isinstance(fa, list) and fa else fa
    if isinstance(fa, dict) and num(fa.get("fitnessAge")):
        D["fa"] = dict(age=round(float(fa["fitnessAge"]), 1), chrono=fa.get("chronologicalAge"), best=num(fa.get("achievableFitnessAge")))
    else:
        D["fa"] = None
    M["fa"] = D["fa"]

    # Schlaf
    D["sm"], D["sleep_ok"] = [], False
    if len(sl) and sl.score.notna().sum() > 10:
        sm = sl.groupby("month").agg(n=("hours", "size"), h=("hours", "mean"), sc=("score", "mean"), rhr=("rhr", "mean"), hrv=("hrv", "mean"))
        D["sm"] = [dict(m=int(m), n=int(x.n), h=round(float(x.h), 2), sc=round(float(x.sc), 2), rhr=None if pd.isna(x.rhr) else round(float(x.rhr), 1),
                        hrv=None if pd.isna(x.hrv) else round(float(x.hrv), 1)) for m, x in sm.iterrows()]
        M["sl"] = sl
    # Schlaf vor Läufen
    M["pairs"] = None
    if len(sl) and len(rr):
        mm = rr.merge(sl, on="date")
        if len(mm) >= 8:
            M["pairs"] = mm

    # Body Battery (Aufladung pro Tag, nach Monat)
    D["bb"] = None
    if len(bb) > 30:
        bb["month"] = bb.date.dt.month
        bm = bb.groupby("month").agg(n=("charged", "size"), c=("charged", "mean"))
        info = dict(m=[dict(m=int(m), n=int(x.n), c=round(float(x.c), 1)) for m, x in bm.iterrows()], mean=round(float(bb.charged.mean()), 1))
        if len(sl) and sl.score.notna().any():
            x = bb.merge(sl, on="date")
            if len(x) > 20:
                info["r_sc"] = round(float(x.charged.corr(x.score)), 2)
                info["n_sc"] = int(len(x))
        D["bb"] = info
    M["bb"] = D["bb"]

    # Stress (Wochenmittel)
    D["stress"] = []
    if len(stress) > 30:
        stress["ws"] = stress.date - pd.to_timedelta(stress.date.dt.day_of_week, unit="D")
        wkm = stress.groupby("ws").stress.mean()
        rows = []
        for w, v in wkm.items():
            sel = a[(a.start >= w) & (a.start < w + pd.Timedelta(days=7))]
            rows.append([str(w.date()), int(round(v)), int(len(sel))])
        D["stress"] = rows
        M["stress_rows"] = rows

    D["pairs"] = bool(M["pairs"] is not None)
    M["a"], M["sl_df"] = a, sl
    return a, M, D


# ----------------------------------------------------------------------------------------
# Texte (alle Zahlen kommen aus der Auswertung; qualitative Sätze sind an Bedingungen geknüpft)
# ----------------------------------------------------------------------------------------
def P(*parts):
    return "".join(f"<p>{p}</p>" for p in parts if p)


def tile(n, l, style=""):
    return f'<div class="tile"><div class="n"{style}>{n}</div><div class="l">{l}</div></div>'


def texts(M, D, name, args):
    T: dict = {}
    year, a, g, r, rr = M["year"], M["a"], M["g"], M["runs"], M["rr"]
    end = pd.Timestamp(M["end"])
    n_runs = len(r)
    mo = lambda m: MONTHS[m - 1]
    T["plan_legend"] = (f'<span><i style="background:#2dd4bf50"></i>{_("Planphase", "Training plan phase")} {dstr(M["plan"][0])} {_("bis", "to")} {dstr(M["plan"][1])}</span>' if M["plan"] else "")
    T["period"] = _(f"1. Januar bis {end.day}. {MONTHS[end.month - 1]} {year}", f"January 1 to {MONTHS[end.month - 1]} {end.day}, {year}")

    # --- Hero
    T["hero"] = (
        (f'<div class="kick">{name}</div>\n    ' if name else "")
        + f'<div class="kick" style="color:var(--mut);margin-top:4px">{T["period"]}</div>\n    <h1>Garmin Wrapped {year}</h1>\n    '
        + '<p class="lead">' + _(
            f'Dein Jahr in Daten: {M["n"]} Einheiten an {M["days"]} Tagen. Alles hier stammt aus deinem Garmin-Konto. Wo Messwerte nur stichprobenartig vorliegen oder fehlen, steht das dabei.',
            f'Your year in data: {M["n"]} activities on {M["days"]} days. Everything here comes from your Garmin account. Where measurements are only available for a sample or are missing, it says so.') + '</p>\n    '
        + '<div class="big">'
        + tile(nf(M["n"]), _(f'Aktivitäten an {M["days"]} Tagen', f'activities on {M["days"]} days')) + tile(nf(M["km"], 1), _("Kilometer gesamt", "kilometers in total")) + tile(nf(M["hours"], 1), _("Stunden in Bewegung", "hours on the move"))
        + tile(nf(M["elev"]), _("Höhenmeter", "meters of ascent")) + tile(nf(M["kcal"]), _("Aktivitäts-Kalorien", "activity calories")) + "</div>\n    "
        + _hero_note(M)
    )

    # --- Mix
    tn, th = M["top_n"], M["top_h"]
    dn, dh = disp(tn), disp(th)
    srt_n = g.n.sort_values(ascending=False)
    srt_h = g.h.sort_values(ascending=False)
    T["h_mix"] = _(f"{dn} dominiert die Einheiten" if tn == th else f"{dh} frisst die Zeit, {dn} die Einheiten",
                   f"{dn} dominates your activities" if tn == th else f"{dh} eats the time, {dn} the activity count")
    T["s0"] = _("Zwei Sichten auf denselben Mix: wie oft du etwas gemacht hast und wie lange es gedauert hat. Fahr über ein Segment oder eine Zeile.",
                "Two views of the same mix: how often you did something and how long it took. Hover over a segment or a row.")
    others_n = [disp(x) for x in srt_n.index[1:3]]
    share3 = srt_n.iloc[:3].sum() / M["n"]
    if not others_n:
        mix_tail_de = mix_tail_en = ""
    elif share3 >= 0.7:
        mix_tail_de, mix_tail_en = f" Zusammen mit {_names(others_n)} deckst du den Großteil deines Jahres ab.", f" Together with {_names(others_n)} it covers most of your year."
    else:
        mix_tail_de, mix_tail_en = f" Dahinter folgen {_names(others_n)}.", f" Next come {_names(others_n)}."
    T["mix_n"] = _(
        f'<b>{dn} ist deine häufigste Sportart</b>: {int(g.n[tn])} von {M["n"]} Einheiten, also {nf(g.n[tn] / M["n"] * 100)} %. {mix_tail_de}',
        f'<b>{dn} is your most frequent sport</b>: {int(g.n[tn])} of {M["n"]} activities, or {nf(g.n[tn] / M["n"] * 100)} %. {mix_tail_en}')
    T["mix_h"] = _(
        f'<b>{dh} ist dein größter Zeitposten</b>: {nf(g.h[th], 1)} Stunden, {nf(g.h[th] / g.h.sum() * 100)} % deiner Bewegungszeit. '
        + (f'Auf Platz zwei liegt {disp(srt_h.index[1])} mit {nf(srt_h.iloc[1], 1)} Stunden.' if len(g) > 1 else ""),
        f'<b>{dh} takes most of your time</b>: {nf(g.h[th], 1)} hours, {nf(g.h[th] / g.h.sum() * 100)} % of your active time. '
        + (f'{disp(srt_h.index[1])} comes second with {nf(srt_h.iloc[1], 1)} hours.' if len(g) > 1 else ""))
    D["t"] = {"mix_n": T["mix_n"], "mix_h": T["mix_h"], "n": nf(M["n"]), "h": nf(M["hours"], 1)}

    # --- Jahresverlauf
    mon_n = a.groupby("month").size().reindex(range(1, 13), fill_value=0)
    full = [m for m in range(1, 13) if m < end.month or (m == end.month and end.day >= 28)]
    holes = [m for m in full if n_runs and (r.month == m).sum() == 0]
    quiet = [m for m in full if mon_n[m] <= max(2, 0.25 * mon_n[full].mean())] if full else []
    top_run_m = r.groupby("month").km.sum().sort_values(ascending=False).index[:2].tolist() if n_runs else []
    T["h_year"] = _("Dein Jahr im Rhythmus der Monate", "Your year, month by month")
    T["s1"] = (_("Dein Laufjahr hatte seine Schwerpunkte im " + " und im ".join(mo(m) for m in sorted(top_run_m)) + ".",
                 "Your running year peaked in " + " and ".join(mo(m) for m in sorted(top_run_m)) + ".")
               if top_run_m else _("Dein Trainingsjahr, Monat für Monat.", "Your training year, month by month."))
    s = []
    if holes:
        s.append(_(f"Im {_join_months(holes)} hast du nicht gelaufen.", f"You did not run in {_join_months(holes)}."))
    if quiet:
        s.append(_(f"Besonders ruhig war der {_join_months(quiet)}, mit nur {_join_counts([int(mon_n[m]) for m in quiet])} Einheit(en).",
                   f"{_join_months(quiet)} {'was' if len(quiet) == 1 else 'were'} especially quiet, with only {_join_counts([int(mon_n[m]) for m in quiet])} activity(ies)."))
    T["t1"] = P(" ".join(s) if s else _("Dein Training verteilt sich ohne große Löcher über das Jahr.", "Your training is spread across the year without big gaps."))

    # --- Fitness
    T["h_fit"] = _("Dein Motor und deine Dosierung", "Your engine and your dosing")
    T["s2"] = _("Aerobe Effizienz heißt hier: wie viele Meter du pro Herzschlag läufst. Je mehr, desto ökonomischer. Gewertet sind alle Läufe ab 5 km.",
                "Aerobic efficiency here means how many meters you run per heartbeat. The more, the more economical. All runs of 5 km or more are counted.")
    if M["plan"] and len(rr):
        pl = rr[(rr.date >= M["plan"][0]) & (rr.date <= M["plan"][1])]
        out = rr.drop(pl.index)
        if len(pl) >= 3 and len(out) >= 3:
            T["t2"] = P(_(f"Im Plan ({len(pl)} Läufe ab 5 km) lag dein Durchschnittspuls bei {nf(pl.avg_hr.mean())}, außerhalb bei {nf(out.avg_hr.mean())}. "
                          f"{nf((out.avg_hr >= 160).mean() * 100)} % der freien Läufe lagen bei Ø 160 oder mehr, im Plan waren es {nf((pl.avg_hr >= 160).mean() * 100)} %.",
                          f"During the plan ({len(pl)} runs of 5 km or more) your average heart rate was {nf(pl.avg_hr.mean())}, outside it {nf(out.avg_hr.mean())}. "
                          f"{nf((out.avg_hr >= 160).mean() * 100)} % of the free runs were at an average of 160 or more, during the plan it was {nf((pl.avg_hr >= 160).mean() * 100)} %."))
    if "t2" not in T:
        T["t2"] = P(_(f"Von {len(rr)} Läufen ab 5 km lagen {int((rr.avg_hr >= 160).sum())} bei einem Durchschnittspuls ab 160. Dein Gesamtdurchschnitt liegt bei {nf(rr.avg_hr.mean())} bpm.",
                      f"Of {len(rr)} runs of 5 km or more, {int((rr.avg_hr >= 160).sum())} had an average heart rate of 160 or higher. Your overall average is {nf(rr.avg_hr.mean())} bpm."))
    q = D["quarters"]
    if len(q) >= 2:
        d_ = (q[-1]["eff"] - q[0]["eff"]) / q[0]["eff"] * 100
        trend_de = "praktisch unverändert" if abs(d_) < 1.5 else ("gestiegen" if d_ > 0 else "gesunken")
        trend_en = "practically unchanged" if abs(d_) < 1.5 else ("risen" if d_ > 0 else "fallen")
        T["t3"] = P(_(f"Die Effizienz ist vom ersten zum letzten Quartal mit Läufen {trend_de} ({nf(q[0]['eff'], 3)} auf {nf(q[-1]['eff'], 3)} m pro Schlag). "
                      "Schnellere Läufe mit höherem Puls verschieben den Wert, deshalb lohnt der Blick auf die lockeren Läufe rechts.",
                      f"Efficiency has {trend_en} from the first to the last quarter with runs ({nf(q[0]['eff'], 3)} to {nf(q[-1]['eff'], 3)} m per beat). "
                      "Faster runs with a higher heart rate shift the value, so the easy runs on the right are worth a look."))
    else:
        T["t3"] = P(_("Für einen Quartalsvergleich liegen zu wenige Läufe vor.", "There are too few runs for a quarterly comparison."))
    e = D["easy"]
    if len(e) >= 2:
        diff = (e[0]["pace"] - e[-1]["pace"]) * 60
        de_ = "gesunken, du wirst also schneller" if diff > 3 else ("gestiegen, du wirst also langsamer" if diff < -3 else "praktisch gleich geblieben")
        en_ = "dropped, so you are getting faster" if diff > 3 else ("risen, so you are getting slower" if diff < -3 else "stayed practically the same")
        T["t4"] = P(_(f"Bei vergleichbarem Puls (Ø 140 bis 155) ist deine Pace von {pace_s(e[0]['pace'])} auf {pace_s(e[-1]['pace'])} min/km {de_}. "
                      f"Das ist der ehrlichste Fitness-Vergleich, auch wenn pro Quartal nur wenige Läufe in diesem Bereich liegen ({_join_counts([x['n'] for x in e])}).",
                      f"At a comparable heart rate (avg 140 to 155) your pace has {en_}, from {pace_s(e[0]['pace'])} to {pace_s(e[-1]['pace'])} min/km. "
                      f"This is the most honest fitness comparison, even though only a few runs per quarter fall into this range ({_join_counts([x['n'] for x in e])})."))
    else:
        T["t4"] = P(_("In diesem Pulsbereich liegen zu wenige Läufe für einen Vergleich über das Jahr.", "Too few runs fall into this heart-rate range for a comparison across the year."))
    hm_ = M["hard_m"]
    if len(hm_):
        hi, lo = hm_.hard.idxmax(), hm_.hard.idxmin()
        pl_de = " In der Planphase war der Anteil harter Läufe deutlich niedriger." if M["plan"] and _plan_lower(M) else ""
        pl_en = " During the plan phase the share of hard runs was clearly lower." if M["plan"] and _plan_lower(M) else ""
        T["t5"] = P(_(f"Am härtesten war der {mo(hi)} ({nf(hm_.hard[hi] * 100)} % der Läufe bei Ø 160 oder mehr), am lockersten der {mo(lo)} ({nf(hm_.hard[lo] * 100)} %)." + pl_de,
                      f"{mo(hi)} was the hardest month ({nf(hm_.hard[hi] * 100)} % of runs at an average of 160 or more), {mo(lo)} the easiest ({nf(hm_.hard[lo] * 100)} %)." + pl_en))
    else:
        T["t5"] = ""
    vo = M["vo2"]
    if len(vo) >= 2:
        mx = max(vo, key=lambda x: x[1])
        T["t6"] = P(_(f"Mit {nf(vo[0][1], 1)} gestartet, Höchstwert {nf(mx[1], 1)} am {dstr(mx[0])}, zuletzt {nf(vo[-1][1], 1)}. "
                      f"Das sind {nf(abs(vo[-1][1] - vo[0][1]), 1)} Punkte {'mehr' if vo[-1][1] > vo[0][1] else 'weniger'} als zum Jahresanfang.",
                      f"Started at {nf(vo[0][1], 1)}, peak of {nf(mx[1], 1)} on {dstr(mx[0])}, most recently {nf(vo[-1][1], 1)}. "
                      f"That is {nf(abs(vo[-1][1] - vo[0][1]), 1)} points {'more' if vo[-1][1] > vo[0][1] else 'less'} than at the start of the year."))
    else:
        T["t6"] = ""
    dr = D["drift"]
    if dr:
        valid = [x for x in dr if not x["note"]]
        ok = [x for x in valid if x["drift"] < 5]
        bits = []
        if valid:
            best_, worst_ = min(valid, key=lambda x: x["drift"]), max(valid, key=lambda x: x["drift"])
            bits.append(_(f"Von {len(valid)} vergleichbaren Läufen lagen {len(ok)} unter 5 %. Am besten gekoppelt war {best_['label']} ({nf(best_['drift'], 1)} %), "
                          f"am stärksten gedriftet {worst_['label']} ({nf(worst_['drift'], 1)} %, Pace {worst_['pace1']} auf {worst_['pace2']}, Puls {nf(worst_['hr1'], 0)} auf {nf(worst_['hr2'], 0)}).",
                          f"Of {len(valid)} comparable runs, {len(ok)} were below 5 %. The best coupling was {best_['label']} ({nf(best_['drift'], 1)} %), "
                          f"the strongest drift {worst_['label']} ({nf(worst_['drift'], 1)} %, pace {worst_['pace1']} to {worst_['pace2']}, heart rate {nf(worst_['hr1'], 0)} to {nf(worst_['hr2'], 0)})."))
        if any(x["note"] for x in dr):
            bits.append(_("Läufe mit bewusster Steigerung sind mit * markiert und nicht als Drift lesbar.", "Runs with a deliberate pace increase are marked with * and cannot be read as drift."))
        T["t7"] = P(*bits, '<span style="color:var(--mut);font-size:13px">' + _(
            "Das ist eine Auswahl längerer Läufe und kein Jahresmittel. Anstiege verfälschen einzelne Kilometer, lies die Werte als Tendenz.",
            "This is a selection of longer runs, not a yearly average. Climbs distort individual kilometers, so read the values as a tendency.") + '</span>')
        T["s3"] = _(f"Ich habe {len(dr)} längere Läufe in zwei Hälften geteilt und verglichen, wie viel Tempo du pro Herzschlag in der ersten und zweiten Hälfte geliefert hast. "
                    "Der erste Abschnitt zählt als Einlaufen und ist nicht dabei. Unter etwa 5 Prozent gilt eine Einheit als gut gekoppelt.",
                    f"I split {len(dr)} longer runs into two halves and compared how much speed you delivered per heartbeat in the first and the second half. "
                    "The first section counts as warm-up and is excluded. Below roughly 5 percent a run counts as well coupled.")
    # Fitness-Alter
    fa = M["fa"]
    fa_html = ""
    if fa:
        tiles = tile(nf(fa["age"], 1), _("Fitness-Alter", "Fitness age") + ((_(f", bei {fa['chrono']} Jahren kalendarisch", f", at a calendar age of {fa['chrono']}")) if fa.get("chrono") else ""))
        if M["vo2"]:
            tiles += tile(nf(M["vo2"][-1][1], 1), _("VO₂max Laufen", "VO₂max running"))
        diff = (fa["chrono"] - fa["age"]) if fa.get("chrono") else None
        txt = P(_((f"Garmin schätzt dich {nf(abs(diff), 1)} Jahre {'jünger' if diff > 0 else 'älter'}, als du bist" if diff is not None else "Garmin schätzt dein Fitness-Alter")
                  + (f", und sieht als erreichbares Ziel {nf(fa['best'], 1)}. " if fa.get("best") else ". ")
                  + "Das ist ein Modellwert aus Ruhepuls, VO₂max und Aktivität, kein Vergleich mit anderen Nutzern. Einen Perzentil-Rang gibt Garmin dafür nicht heraus.",
                  (f"Garmin estimates you to be {nf(abs(diff), 1)} years {'younger' if diff > 0 else 'older'} than you are" if diff is not None else "Garmin estimates your fitness age")
                  + (f", and sees {nf(fa['best'], 1)} as an achievable target. " if fa.get("best") else ". ")
                  + "This is a model value based on resting heart rate, VO₂max and activity, not a comparison with other users. Garmin does not publish a percentile rank for it."))
        fa_html = (f'<div class="card" style="margin-top:14px" data-need="fa">\n    <div class="row-h"><h3>{_("Wo du laut Garmin stehst", "Where Garmin places you")}</h3></div>\n'
                   f'    <div class="big" style="margin-top:0">{tiles}</div>\n    <div class="take">{txt}</div>\n  </div>')
    T["standing"] = fa_html

    # --- Belastung
    z = D["zt"]
    if z:
        p = z["p"]
        mid_hard = p[2] + p[3] + p[4]
        T["h_load"] = (_("Du trainierst meist im mittleren bis harten Bereich", "You mostly train in the medium to hard range") if mid_hard >= 70 else
                       _("Dein Training ist gut verteilt", "Your training is well distributed") if p[0] + p[1] >= 50 else
                       _("Dein Training liegt zwischen locker und mittel", "Your training sits between easy and medium"))
        zq = D["zq"]
        best_q = max(zq, key=lambda x: x["p"][0] + x["p"][1])
        T["t9"] = P(_(f"Etwa {nf(mid_hard)} % der Zeit in deinen Läufen liegen in Zone 3 bis 5, nur {nf(p[0] + p[1])} % in den lockeren Zonen 1 und 2. "
                      f"Überwiegend locker waren {M['z_easy_runs']} von {M['z_n']} Läufen, überwiegend in Zone 3 oder höher {M['z_hard_runs']}. "
                      f"Am lockersten warst du im Q{best_q['q']} ({nf(best_q['p'][0] + best_q['p'][1])} % in Zone 1 und 2).",
                      f"About {nf(mid_hard)} % of your running time is in zones 3 to 5, only {nf(p[0] + p[1])} % in the easy zones 1 and 2. "
                      f"{M['z_easy_runs']} of {M['z_n']} runs were mostly easy, {M['z_hard_runs']} were mostly in zone 3 or higher. "
                      f"You were easiest in Q{best_q['q']} ({nf(best_q['p'][0] + best_q['p'][1])} % in zones 1 and 2)."),
                    '<span style="color:var(--mut);font-size:13px">' + _(
                        "Die Zonen stammen von Garmin und hängen an deinem Maximalpuls. Läufe an der Zonengrenze können je nach Einstellung kippen.",
                        "The zones come from Garmin and depend on your maximum heart rate. Runs near a zone boundary can tip over depending on the setting.") + '</span>')
    else:
        T["h_load"] = _("Belastung und Intensität", "Load and intensity")
    T["s4"] = (_("Training Effect und Herzfrequenzzonen zeigen, wie hart deine Läufe tatsächlich waren.", "Training Effect and heart-rate zones show how hard your runs really were.")
               if M["has_runs"] else _("Training Effect und Trainingslast zeigen, wie hart deine Einheiten tatsächlich waren.", "Training Effect and training load show how hard your activities really were."))
    tem = D["tem"]
    if tem:
        top = sorted(tem, key=lambda x: -x["load"])[:2]
        covered = {x["m"] for x in tem}
        empty = [m for m in full if m not in covered and mon_n[m] > 0]
        T["t10"] = P(_(f"Deine Trainingslast war im {_join_months([x['m'] for x in top])} am höchsten ({_join_counts([nf(x['load']) for x in top])}). "
                       + (f"Im {_join_months(empty)} liegt sie nicht vor, weil dort keine Läufe mit Trainingslast erfasst sind." if empty else ""),
                       f"Your training load was highest in {_join_months([x['m'] for x in top])} ({_join_counts([nf(x['load']) for x in top])}). "
                       + (f"It is not available for {_join_months(empty)}, because no runs with training load were recorded there." if empty else "")))
        te = M["te"]
        n_te = len(te)
        c3, c25, c4, an1 = int((te.ae >= 3).sum()), int((te.ae < 2.5).sum()), int((te.ae >= 4).sum()), int((te.an.fillna(0) >= 1).sum())
        T["tiles_te"] = tile(f"{c3}/{n_te}", _("Einheiten mit aerobem Effekt ab 3,0", "activities with aerobic effect of 3.0 or more")) + tile(str(an1), _("Einheiten mit anaerobem Effekt ab 1,0", "activities with anaerobic effect of 1.0 or more"))
        T["t11"] = P(_(f"{c3} von {n_te} Einheiten bewertet Garmin als verbessernd oder stärker (aerober Effekt ab 3,0). Wirklich leicht (unter 2,5) waren {c25}. "
                       f"Richtig fordernde Reize ab 4,0 gab es {c4}-mal.",
                       f"Garmin rates {c3} of {n_te} activities as improving or stronger (aerobic effect of 3.0 or more). Only {c25} were really light (below 2.5). "
                       f"There were {c4} truly demanding stimuli of 4.0 or more."))
    else:
        T["t10"] = T["t11"] = ""
        T["tiles_te"] = ""

    # --- Muster
    wd = M["wd"]
    top_wd, low_wd = int(wd.n.idxmax()), int(wd.n.idxmin())
    if wd.n.max() / wd.n.sum() >= 0.22:
        T["h_pat"] = _(f"Der {WD_L[top_wd]} gehört dir", f"{WD_L[top_wd]} is your day")
    else:
        T["h_pat"] = _("Dein Training verteilt sich über die Woche", "Your training is spread across the week")
    T["s5"] = _("Wann du trainierst, wie konstant du bist und wo die Einbrüche liegen.", "When you train, how consistent you are and where the dips are.")
    bk = {x["bucket"]: x for x in D["bucket"]}
    if len(bk) >= 2:
        bb_, bw_ = max(bk.values(), key=lambda x: x["eff"]), min(bk.values(), key=lambda x: x["eff"])
        most = max(M["bucket_all"], key=M["bucket_all"].get)
        least = min(M["bucket_all"], key=M["bucket_all"].get)
        w1 = lambda s_: s_.split(" ")[0]
        T["t13"] = P(_(f"{w1(bb_['bucket'])} holst du am meisten aus jedem Herzschlag ({nf(bb_['eff'], 3)} m), {w1(bw_['bucket']).lower()} am wenigsten ({nf(bw_['eff'], 3)}). "
                       f"Belegen lässt sich das nicht, denn die Läufe sind unterschiedliche Trainingsarten. Insgesamt trainierst du am häufigsten {w1(most).lower()} und am seltensten {w1(least).lower()}.",
                       f"{w1(bb_['bucket'])} is when you get the most out of every heartbeat ({nf(bb_['eff'], 3)} m), {w1(bw_['bucket']).lower()} the least ({nf(bw_['eff'], 3)}). "
                       f"This cannot be proven, because the runs are different kinds of training. Overall you train most often in the {w1(most).lower()} and least often in the {w1(least).lower()}."))
    else:
        T["t13"] = ""
    hm = M["hm"]
    bi = np.unravel_index(hm.argmax(), hm.shape)
    T["tiles_weekend"] = tile(f"{100 - M['we_n']} %", _("der Einheiten unter der Woche", "of activities on weekdays")) + tile(f"{M['we_n']} %", _(f"am Wochenende ({M['we_h']} % der Zeit)", f"on weekends ({M['we_h']} % of the time)"))
    T["t14"] = P(_(f"Dein stärkster Tag ist der {WD_L[top_wd]} mit {int(wd.n[top_wd])} Einheiten und {nf(wd.h[top_wd], 1)} Stunden, der ruhigste der {WD_L[low_wd]} mit {int(wd.n[low_wd])}. "
                   f"Das häufigste Zeitfenster ist {WD_L[bi[0]][:2]} {M['hm_blocks'][bi[1]]} Uhr mit {int(hm[bi])} Einheiten.",
                   f"Your busiest day is {WD_L[top_wd]} with {int(wd.n[top_wd])} activities and {nf(wd.h[top_wd], 1)} hours, the quietest is {WD_L[low_wd]} with {int(wd.n[low_wd])}. "
                   f"The most common time slot is {WD_L[bi[0]][:3]} {M['hm_blocks'][bi[1]]} with {int(hm[bi])} activities."))
    we = M["we_n"]
    T["h_weekend"] = (_("Kein Wochenend-Krieger", "Not a weekend warrior") if we < 35 else
                      _("Ausgewogene Woche", "A balanced week") if we <= 50 else
                      _("Wochenend-Krieger", "Weekend warrior"))
    sp, cons = M["streak"], M["consec"]
    T["tiles_streak"] = (tile(str(sp[0]), _(f"Tage Serie ohne mehr als 2 Tage Pause ({dstr(sp[1])} bis {dstr(sp[2])}, {sp[3]} aktive Tage)", f"days of streak without more than 2 days off ({dstr(sp[1])} to {dstr(sp[2])}, {sp[3]} active days)"))
                         + tile(str(cons[0]), _(f"Tage am Stück aktiv ({dstr(cons[1])} bis {dstr(cons[2])})", f"days in a row active ({dstr(cons[1])} to {dstr(cons[2])})"))
                         + tile(f"{M['weeks_act']}/{M['weeks_tot']}", _("Kalenderwochen mit mindestens einer Einheit", "calendar weeks with at least one activity")))
    T["gap_rows"] = "\n      ".join(f"<tr><td>{dstr(d0)} {_('bis', 'to')} {dstr(d1)}</td><td>{n}</td></tr>" for d0, d1, n in M["gaps"])
    T["t15"] = P(_(f"Deine längste Serie lief vom {dstr(sp[1])} bis {dstr(sp[2])}. Die größte Pause lag zwischen {dstr(M['gaps'][0][0])} und {dstr(M['gaps'][0][1])} ({M['gaps'][0][2]} Tage). "
                   "Warum Pausen entstanden sind, geben die Daten nicht her.",
                   f"Your longest streak ran from {dstr(sp[1])} to {dstr(sp[2])}. The biggest break was between {dstr(M['gaps'][0][0])} and {dstr(M['gaps'][0][1])} ({M['gaps'][0][2]} days). "
                   "The data does not say why breaks happened."))

    # --- Erholung
    sm = D["sm"]
    sl = M.get("sl")
    if sm:
        h1, h2 = sl[:len(sl) // 2], sl[len(sl) // 2:]
        better = h2.score.mean() > h1.score.mean() + 2
        short = (sl.hours < 7).mean() > 0.5
        T["h_rec"] = _(("Dein Schlaf wird besser" if better else "Dein Schlaf im Jahresverlauf") + (", ist aber weiter knapp" if short else ""),
                       ("Your sleep is getting better" if better else "Your sleep across the year") + (", but is still short" if short else ""))
        nbb = sum(x['n'] for x in D['bb']['m']) if D["bb"] else 0
        T["s6"] = _(f"Grundlage sind {len(sl)} Nächte" + (f", dazu {nbb} Tage mit Body Battery" if D["bb"] else "") + (" und der Wochenstress" if D["stress"] else "") + ".",
                    f"This is based on {len(sl)} nights" + (f", plus {nbb} days of Body Battery" if D["bb"] else "") + (" and weekly stress" if D["stress"] else "") + ".")
        bm = max(sm, key=lambda x: x["sc"])
        T["t16"] = P(_(f"Dein Schlafscore liegt im Schnitt bei {nf(sl.score.mean())}. In der ersten Jahreshälfte der Daten waren es {nf(h1.score.mean())}, in der zweiten {nf(h2.score.mean())}; "
                       f"die Schlafdauer ging dabei von {nf(h1.hours.mean(), 1)} auf {nf(h2.hours.mean(), 1)} Stunden. Die Bestmarke steht im {mo(bm['m'])} ({nf(bm['sc'])}).",
                       f"Your sleep score averages {nf(sl.score.mean())}. In the first half of the data it was {nf(h1.score.mean())}, in the second {nf(h2.score.mean())}; "
                       f"sleep duration went from {nf(h1.hours.mean(), 1)} to {nf(h2.hours.mean(), 1)} hours. The best month is {mo(bm['m'])} ({nf(bm['sc'])})."),
                      _(f"{nf((sl.hours < 7).mean() * 100)} % deiner Nächte liegen unter sieben Stunden, {nf((sl.hours < 6).mean() * 100)} % unter sechs."
                        + (f" Der Ruhepuls {'bleibt' if sl.rhr.max() - sl.rhr.min() <= 4 else 'schwankt'} mit {nf(sl.rhr.min())} bis {nf(sl.rhr.max())} bpm in den Monatswerten {'stabil' if sl.rhr.max() - sl.rhr.min() <= 4 else 'zwischen diesen Werten'}." if sl.rhr.notna().any() else ""),
                        f"{nf((sl.hours < 7).mean() * 100)} % of your nights are under seven hours, {nf((sl.hours < 6).mean() * 100)} % under six."
                        + (f" Your resting heart rate {'stays stable at' if sl.rhr.max() - sl.rhr.min() <= 4 else 'varies between'} {nf(sl.rhr.min())} {'to' if sl.rhr.max() - sl.rhr.min() <= 4 else 'and'} {nf(sl.rhr.max())} bpm in the monthly values." if sl.rhr.notna().any() else "")))
    else:
        T["h_rec"] = _("Regeneration und Alltag", "Recovery and everyday life")
        T["s6"] = _("Schlafdaten lagen für dieses Jahr nicht vor.", "No sleep data was available for this year.")
    bb = D["bb"]
    if bb:
        best_m = max(bb["m"], key=lambda x: x["c"])
        corr_de = ("Die Aufladung hängt klar am Schlaf" if bb.get("r_sc", 0) >= 0.5 else "Ein klarer Zusammenhang mit dem Schlaf zeigt sich nicht")
        corr_en = ("Recharging clearly depends on sleep" if bb.get("r_sc", 0) >= 0.5 else "There is no clear link with sleep")
        T["t17"] = P(_(f"An einem durchschnittlichen Tag lädt sich deine Body Battery um {nf(bb['mean'])} Punkte auf. Am besten lief es im {mo(best_m['m'])} ({nf(best_m['c'])}). "
                       + (f"{corr_de}: Zwischen Schlafscore und Aufladung liegt eine Korrelation von {nf(bb['r_sc'], 2)} (n = {bb['n_sc']})." if bb.get("r_sc") is not None else ""),
                       f"On an average day your Body Battery recharges by {nf(bb['mean'])} points. It was best in {mo(best_m['m'])} ({nf(best_m['c'])}). "
                       + (f"{corr_en}: the correlation between sleep score and recharge is {nf(bb['r_sc'], 2)} (n = {bb['n_sc']})." if bb.get("r_sc") is not None else "")))
    st = M.get("stress_rows")
    if st:
        vals = [x[1] for x in st]
        act = [x[1] for x in st if x[2] >= 3]
        quiet_ = [x[1] for x in st if x[2] == 0]
        T["t18"] = P(_(f"Dein Wochenstress liegt im Schnitt bei {nf(np.mean(vals))} (Spanne {min(vals)} bis {max(vals)})."
                       + (f" Wochen ohne Einheit liegen bei {nf(np.mean(quiet_), 1)}, Wochen mit mindestens drei Einheiten bei {nf(np.mean(act), 1)}." if quiet_ and act else ""),
                       f"Your weekly stress averages {nf(np.mean(vals))} (range {min(vals)} to {max(vals)})."
                       + (f" Weeks without an activity are at {nf(np.mean(quiet_), 1)}, weeks with at least three activities at {nf(np.mean(act), 1)}." if quiet_ and act else "")))
    pr = M["pairs"]
    if pr is not None:
        rcorr = float(pr.score.corr(pr.eff))
        sh = pr.loc[pr.hours.idxmin()]
        T["t19"] = P(_(f"Für {len(pr)} Läufe ab 5 km habe ich die Nacht davor. Der Zusammenhang zwischen Schlafscore und Effizienz ist mit r = {nf(rcorr, 2)} "
                       f"{'kaum vorhanden' if abs(rcorr) < 0.3 else 'erkennbar'}. Nach deiner kürzesten Nacht ({nf(sh.hours, 1)} Stunden, Score {nf(sh.score)}) lief es mit {pace_s(sh.pace)} min/km bei Ø {nf(sh.avg_hr)} bpm.",
                       f"For {len(pr)} runs of 5 km or more I have the night before. The link between sleep score and efficiency is {'barely there' if abs(rcorr) < 0.3 else 'visible'} at r = {nf(rcorr, 2)}. "
                       f"After your shortest night ({nf(sh.hours, 1)} hours, score {nf(sh.score)}) you ran {pace_s(sh.pace)} min/km at an average of {nf(sh.avg_hr)} bpm."))

    # --- Rekorde
    T["h_rec2"] = _("Deine Rekorde", "Your records")
    T["s7"] = _("Anstrengend heißt hier: die meisten Kalorien.", "Hardest here means: the most calories.")
    recs = []
    lt = a.loc[a.dur_s.idxmax()]
    recs.append((_("Längste Einheit", "Longest activity"), hms(lt.dur_s) + " h", _(f"{disp(GRP_LABEL[lt.type])} am {dstr(lt.start)}: {nf(lt.km, 1)} km" + (f", {nf(lt.elev)} Höhenmeter" if lt.elev else ""),
                                                                                  f"{disp(GRP_LABEL[lt.type])} on {dstr(lt.start)}: {nf(lt.km, 1)} km" + (f", {nf(lt.elev)} m of ascent" if lt.elev else ""))))
    mk = a.loc[a.cal.idxmax()]
    recs.append((_("Anstrengendste Einheit", "Hardest activity"), f"{nf(mk.cal)} kcal", _(f"{disp(GRP_LABEL[mk.type])} am {dstr(mk.start)}, {hms(mk.dur_s)} h", f"{disp(GRP_LABEL[mk.type])} on {dstr(mk.start)}, {hms(mk.dur_s)} h")))
    if len(rr):
        f5 = rr.loc[rr.pace.idxmin()]
        recs.append((_("Schnellster Lauf ab 5 km", "Fastest run of 5 km or more"), pace_s(f5.pace), _(f"min/km am {dstr(f5.start)}, {nf(f5.km, 1)} km bei Ø {nf(f5.avg_hr)} bpm", f"min/km on {dstr(f5.start)}, {nf(f5.km, 1)} km at an average of {nf(f5.avg_hr)} bpm")))
        r10 = rr[rr.km >= 9.9]
        if len(r10):
            f10 = r10.loc[r10.pace.idxmin()]
            recs.append((_("Schnellster Lauf ab 10 km", "Fastest run of 10 km or more"), pace_s(f10.pace), _(f"min/km am {dstr(f10.start)}, {nf(f10.km, 1)} km in {hms(f10.dur_s)}", f"min/km on {dstr(f10.start)}, {nf(f10.km, 1)} km in {hms(f10.dur_s)}")))
        ll = r.loc[r.km.idxmax()]
        recs.append((_("Längster Lauf", "Longest run"), f"{nf(ll.km, 1)} km", _(f"{dstr(ll.start)} in {hms(ll.dur_s)} h, Ø {nf(ll.avg_hr)} bpm", f"{dstr(ll.start)} in {hms(ll.dur_s)} h, avg {nf(ll.avg_hr)} bpm")))
    if a.max_hr.notna().any():
        mh_ = a.loc[a.max_hr.idxmax()]
        recs.append((_("Höchster Puls", "Highest heart rate"), nf(mh_.max_hr), _(f"bpm am {dstr(mh_.start)} ({disp(GRP_LABEL[mh_.type])})", f"bpm on {dstr(mh_.start)} ({disp(GRP_LABEL[mh_.type])})")))
    if a.load.notna().any():
        ml = a.loc[a.load.idxmax()]
        recs.append((_("Höchste Trainingslast", "Highest training load"), nf(ml.load), _(f"am {dstr(ml.start)}, {disp(GRP_LABEL[ml.type])} über {nf(ml.km, 1)} km", f"on {dstr(ml.start)}, {disp(GRP_LABEL[ml.type])} over {nf(ml.km, 1)} km")))
    T["records"] = "".join(f'<div class="tile"><div class="l" style="margin:0 0 8px">{t}</div><div class="n">{v}</div><div class="l">{d}</div></div>' for t, v, d in recs[:6])

    # --- Profil
    adj = GRP_ADJ.get(th, "Allround")
    noun = NOUN_DE.get(tn, "Allrounder")
    adj_en = NOUN_EN.get(tn, "Allrounder")
    T["h_prof"] = _(f"Der {adj}-{noun}" if tn != th else f"Der {noun} durch und durch", f"The {disp(th)} {adj_en}" if tn != th else f"The {adj_en} through and through")
    if g.n[tn] / M["n"] >= 0.4:
        T["s8"] = _(f"Ein {WD_L[top_wd]}s-Sportler mit klarem Schwerpunkt auf {dn}.", f"A {WD_L[top_wd]} athlete with a clear focus on {dn}.")
    else:
        T["s8"] = _(f"Ein {WD_L[top_wd]}s-Sportler mit breitem Mix, am häufigsten {dn}.", f"A {WD_L[top_wd]} athlete with a broad mix, most often {dn}.")
    if tn == th:
        proof1 = _(f"<b>{dh} führt bei den Einheiten ({nf(g.n[tn] / g.n.sum() * 100)} %) und bei der Zeit ({nf(g.h[th] / g.h.sum() * 100)} %).</b> {int(g.n[th])} Einheiten und {nf(g.h[th], 1)} Stunden.",
                   f"<b>{dh} leads in activity count ({nf(g.n[tn] / g.n.sum() * 100)} %) and in time ({nf(g.h[th] / g.h.sum() * 100)} %).</b> {int(g.n[th])} activities and {nf(g.h[th], 1)} hours.")
    else:
        proof1 = None
    proofs = [(_("Beweis 1", "Proof 1"), proof1 or _(f"<b>{dh} macht {nf(g.h[th] / g.h.sum() * 100)} % deiner Zeit aus, aber {nf(g.n[th] / g.n.sum() * 100)} % der Einheiten.</b> {int(g.n[th])} Einheiten und {nf(g.h[th], 1)} Stunden. "
                                           f"{dn} führt bei den Einheiten ({nf(g.n[tn] / g.n.sum() * 100)} %), {dh} bei der Zeit.",
                                           f"<b>{dh} makes up {nf(g.h[th] / g.h.sum() * 100)} % of your time, but only {nf(g.n[th] / g.n.sum() * 100)} % of the activities.</b> {int(g.n[th])} activities and {nf(g.h[th], 1)} hours. "
                                           f"{dn} leads in activity count ({nf(g.n[tn] / g.n.sum() * 100)} %), {dh} in time.")),
              (_("Beweis 2", "Proof 2"), _(f"<b>Der {WD_L[top_wd]} ist dein stärkster Tag.</b> {int(wd.n[top_wd])} Einheiten und {nf(wd.h[top_wd], 1)} Stunden. Der {WD_L[low_wd]} ist mit {int(wd.n[low_wd])} der ruhigste.",
                                           f"<b>{WD_L[top_wd]} is your strongest day.</b> {int(wd.n[top_wd])} activities and {nf(wd.h[top_wd], 1)} hours. {WD_L[low_wd]} is the quietest with {int(wd.n[low_wd])}."))]
    if D["zq"] and len(D["zq"]) >= 2:
        eq = [(x["q"], x["p"][0] + x["p"][1]) for x in D["zq"]]
        hi_, lo_ = max(eq, key=lambda x: x[1]), min(eq, key=lambda x: x[1])
        easy_all = D["zt"]["p"][0] + D["zt"]["p"][1]
        lead_de, lead_en = (("Locker ist bei dir die Ausnahme.", "Easy is the exception for you.") if easy_all < 35 else
                            ("Locker ist bei dir die Regel.", "Easy is the rule for you.") if easy_all >= 50 else
                            ("Locker und fordernd halten sich bei dir die Waage.", "Easy and demanding running are balanced for you."))
        proofs.append((_("Beweis 3", "Proof 3"), _(f"<b>{lead_de}</b> Im Q{hi_[0]} lagen {nf(hi_[1])} % deiner Laufzeit in den lockeren Zonen, im Q{lo_[0]} nur {nf(lo_[1])} %.",
                                                   f"<b>{lead_en}</b> In Q{hi_[0]} {nf(hi_[1])} % of your running time was in the easy zones, in Q{lo_[0]} only {nf(lo_[1])} %.")))
    elif M["hard_share"] is not None:
        tail_de, tail_en = ((" Du läufst gern am oberen Ende.", " You like running at the upper end.") if M["hard_share"] >= 50 else
                            (" Du bleibst meist im lockeren bis mittleren Bereich.", " You mostly stay in the easy to medium range.") if M["hard_share"] <= 20 else ("", ""))
        proofs.append((_("Beweis 3", "Proof 3"), _(f"<b>{nf(M['hard_share'])} % deiner Läufe liegen bei Ø 160 bpm oder mehr.</b>{tail_de}",
                                                   f"<b>{nf(M['hard_share'])} % of your runs are at an average of 160 bpm or more.</b>{tail_en}")))
    T["proofs"] = "".join(f'<div class="tile" style="background:#05050599"><div class="kick">{t}</div><p style="margin-top:8px">{b}</p></div>' for t, b in proofs)

    # --- Empfehlungen
    rec_cards = []
    if M["has_runs"]:
        if D["zt"] and D["zt"]["p"][2] + D["zt"]["p"][3] + D["zt"]["p"][4] >= 65:
            rec_cards.append((_("Mach lockere Läufe wirklich locker", "Make easy runs truly easy"),
                              _(f"Zwei von drei Läufen pro Woche sollten im lockeren Bereich bleiben, auch wenn die Pace dann langsam wirkt. Aktuell landen {M['z_hard_runs']} von {M['z_n']} Läufen überwiegend in Zone 3 und höher.",
                                f"Two out of three runs per week should stay in the easy range, even if the pace then feels slow. Right now {M['z_hard_runs']} of {M['z_n']} runs end up mostly in zone 3 or higher.")))
        elif D["zt"]:
            rec_cards.append((_("Setze gezielt harte Reize", "Set hard stimuli on purpose"),
                              _(f"Deine lockeren Läufe sitzen ({nf(D['zt']['p'][0] + D['zt']['p'][1])} % in Zone 1 und 2). Ergänze pro Woche einen kurzen Tempoblock, um die Schwelle zu trainieren.",
                                f"Your easy runs are on point ({nf(D['zt']['p'][0] + D['zt']['p'][1])} % in zones 1 and 2). Add one short tempo block per week to train your threshold.")))
        else:
            rec_cards.append((_("Dosiere bewusst", "Dose consciously"),
                              _(f"{nf(M['hard_share'] or 0)} % deiner Läufe liegen bei Ø 160 bpm oder mehr. Plane pro Woche mindestens einen Lauf, der sich fast zu leicht anfühlt.",
                                f"{nf(M['hard_share'] or 0)} % of your runs are at an average of 160 bpm or more. Plan at least one run per week that feels almost too easy.")))
        vd = [x for x in D["drift"] if not x["note"]]
        if vd and max(x["drift"] for x in vd) >= 8:
            w_ = max(vd, key=lambda x: x["drift"])
            rec_cards.append((_("Starte lange Läufe langsamer", "Start long runs slower"),
                              _(f"Am {w_['label']} wurde die zweite Hälfte deutlich teurer als die erste. Nimm bei langen Läufen die ersten Kilometer etwa 15 bis 20 Sekunden pro Kilometer langsamer. Ziel ist ein Drift unter 5 Prozent.",
                                f"On {w_['label']} the second half became much more expensive than the first. On long runs take the first kilometers about 15 to 20 seconds per kilometer slower. The goal is a drift below 5 percent.")))
        else:
            rec_cards.append((_("Halte dein Tempo gleichmäßig", "Keep your pace even"),
                              _("Deine Drift-Werte sind unauffällig. Bleib bei gleichmäßigem Anlaufen und steigere lange Läufe zuerst über die Zeit, dann über das Tempo.",
                                "Your drift values are unremarkable. Keep starting evenly and build long runs first through time, then through pace.")))
    else:
        te_ = M.get("te")
        if te_ is not None and len(te_):
            n_te_, c25_, c3_ = len(te_), int((te_.ae < 2.5).sum()), int((te_.ae >= 3).sum())
            if c25_ / n_te_ >= 0.6:
                rec_cards.append((_("Setze gezielt fordernde Reize", "Set demanding stimuli on purpose"),
                                  _(f"{c25_} von {n_te_} Einheiten waren für Garmin leicht (aerober Effekt unter 2,5). Plane pro Woche eine Einheit, die bewusst über 3,0 liegt.",
                                    f"Garmin rates {c25_} of {n_te_} activities as light (aerobic effect below 2.5). Plan one activity per week that is deliberately above 3.0.")))
            else:
                rec_cards.append((_("Mische bewusst lockere Tage dazu", "Mix in deliberately easy days"),
                                  _(f"{c3_} von {n_te_} Einheiten lagen bei einem aeroben Effekt ab 3,0. Damit die harten Einheiten wirken, brauchen sie lockere Tage dazwischen.",
                                    f"{c3_} of {n_te_} activities had an aerobic effect of 3.0 or more. For the hard sessions to work they need easy days in between.")))
        sl_ = M.get("sl")
        if sl_ is not None and len(sl_) and (sl_.hours < 7).mean() > 0.5:
            rec_cards.append((_("Hol dir mehr Schlaf", "Get more sleep"),
                              _(f"{nf((sl_.hours < 7).mean() * 100)} % deiner Nächte liegen unter sieben Stunden. An Trainingstagen früher ins Bett zu gehen ist der einfachste Hebel.",
                                f"{nf((sl_.hours < 7).mean() * 100)} % of your nights are under seven hours. Going to bed earlier on training days is the easiest lever.")))
        elif M["focus"]:
            f0 = M["focus"][0]
            rec_cards.append((_(f"Plane {disp(f0)} fest ein", f"Schedule {disp(f0)}"),
                              _(f"{disp(f0)} macht {nf(g.h[f0] / g.h.sum() * 100)} % deiner Bewegungszeit aus. Feste Termine dafür halten die Woche stabil, bevor andere Einheiten sie füllen.",
                                f"{disp(f0)} makes up {nf(g.h[f0] / g.h.sum() * 100)} % of your active time. Fixed slots for it keep the week stable before other activities fill it.")))
    gap = M["gaps"][0]
    long_streak = M["streak"][0] >= 14
    streak_de = f" Deine beste Serie ({M['streak'][0]} Tage) zeigt, dass Konstanz dir liegt." if long_streak else ""
    streak_en = f" Your best streak ({M['streak'][0]} days) shows that consistency suits you." if long_streak else ""
    rec_cards.append((_("Leg dir eine Mindestdosis fest", "Set a minimum dose"),
                      _(f"Deine größte Pause dauerte {gap[2]} Tage ({dstr(gap[0])} bis {dstr(gap[1])}). Zwei Einheiten pro Woche, auch in Urlaubs- oder Nebensaison-Phasen, halten dein Niveau. {streak_de}",
                        f"Your biggest break lasted {gap[2]} days ({dstr(gap[0])} to {dstr(gap[1])}). Two activities per week, even during vacations or off-season phases, keep your level. {streak_en}")))
    T["h_levers"] = {1: _("Ein Hebel aus deinen Daten", "One lever from your data"), 2: _("Zwei Hebel aus deinen Daten", "Two levers from your data")}.get(len(rec_cards), _("Drei Hebel aus deinen Daten", "Three levers from your data"))
    T["recs"] = "".join(f'<div class="card"><div class="tile" style="border:0;padding:0;background:none"><div class="n">{i + 1}</div></div><h3 style="font-size:17px;margin:10px 0 8px">{t}</h3><p style="color:var(--mut)">{b}</p></div>' for i, (t, b) in enumerate(rec_cards))

    # --- Datengrundlage
    full_, sample = [_(f"alle {M['n']} Aktivitäten {year}", f"all {M['n']} activities of {year}")], []
    if D["tem"]:
        full_.append(_(f"Training Effect und Trainingslast für {sum(x['n'] for x in D['tem'])} Einheiten", f"Training Effect and training load for {sum(x['n'] for x in D['tem'])} activities"))
    if D["zt"]:
        full_.append(_(f"Herzfrequenzzonen für {D['zt']['n']} Läufe", f"heart-rate zones for {D['zt']['n']} runs"))
    if D["stress"]:
        full_.append(_("Wochenstress", "weekly stress"))
    if D["vo2"]:
        full_.append(_(f"VO₂max ({len(D['vo2'])} Messpunkte)", f"VO₂max ({len(D['vo2'])} data points)"))
    if D["sm"]:
        sample.append(_(f"Schlaf aus {len(sl)} Nächten", f"sleep from {len(sl)} nights"))
    if D["bb"]:
        sample.append(_("Body Battery (Aufladung pro Tag)", "Body Battery (recharge per day)"))
    if D["drift"]:
        sample.append(_(f"Cardiac Drift aus {len(D['drift'])} ausgewählten Läufen mit Rundendaten", f"cardiac drift from {len(D['drift'])} selected runs with lap data"))
    missing = [n for n, v in [("Training Effect", D["tem"]), (_("Herzfrequenzzonen", "heart-rate zones"), D["zq"] or not M["has_runs"]), ("Cardiac Drift", D["drift"] or not M["has_runs"]), (_("Schlaf", "sleep"), D["sm"]), ("Body Battery", D["bb"]),
                              (_("Stress", "stress"), D["stress"]), ("VO₂max", D["vo2"]), (_("Fitness-Alter", "fitness age"), D["fa"])] if not v]
    T["basis"] = ('<b style="color:var(--text)">' + _("Vollständig:", "Complete:") + '</b> ' + ", ".join(full_) + ". "
                  + ('<b style="color:var(--text)">' + _("Teilweise:", "Partial:") + '</b> ' + ", ".join(sample) + ". " if sample else "")
                  + ('<b style="color:var(--text)">' + _("Nicht verfügbar und daher ausgelassen:", "Not available and therefore left out:") + '</b> ' + ", ".join(missing) + ". " if missing else "")
                  + ("" if M["has_runs"] else _("Auswertungen speziell für Läufe entfallen, weil in diesem Jahr zu wenige Läufe vorliegen. ", "Run-specific analyses are skipped because there are too few runs this year. "))
                  + _("Leistung in Watt und Temperatur werden nicht ausgewertet.", "Power in watts and temperature are not analyzed."))
    T["footer"] = _(f"Garmin Wrapped {year} · Stand {end.day}. {MONTHS[end.month - 1]} {end.year} · Daten aus Garmin Connect", f"Garmin Wrapped {year} · as of {MONTHS[end.month - 1]} {end.day}, {end.year} · data from Garmin Connect")
    if not M["has_runs"]:
        for k_ in ("t2", "t3", "t4", "t5", "t13", "t19"):
            T[k_] = ""
        T["h_fit"] = _("Dein Fitnessniveau", "Your fitness level")
        T["s2"] = _("Garmins Schätzwerte für deine Ausdauer.", "Garmin's estimates for your endurance.")
    T["focus_sections"] = focus_sections(M)
    T["focus_nav"] = "".join(f'<a href="#{"hauptsport" if i == 0 else f"hauptsport{i + 1}"}">{_("Hauptsport", "Main sport") if i == 0 and M["focus_main"] else disp(g_)}</a>' for i, g_ in enumerate(M["focus"]))
    return T


# ----------------------------------------------------------------------------------------
# Kapitel "Dein Hauptsport" (häufigste Nicht-Lauf-Sportarten, serverseitig als SVG gerendert)
# ----------------------------------------------------------------------------------------
def _bars_svg(vals, labels, color, unit, aria, dec=1):
    W, H, L, B, Tp, R = 640, 210, 38, 26, 12, 8
    mx = max(vals) if max(vals) > 0 else 1
    step = 10 ** math.floor(math.log10(mx))
    top = math.ceil(mx / step) * step if mx / step > 2 else math.ceil(mx / (step / 2)) * (step / 2)
    if top >= 4:
        top = math.ceil(top / 2) * 2  # Mittellinie bleibt eine ganze Zahl
    bw = (W - L - R) / len(vals)
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{aria}">']
    for k in range(3):
        v = top * k / 2
        y = Tp + (1 - v / top) * (H - Tp - B)
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="#ffffff22"/><text x="{L - 6}" y="{y + 4:.1f}" text-anchor="end">{nf(v, 0 if top >= 4 else 1)}</text>')
    for i, (v, lab) in enumerate(zip(vals, labels)):
        h = (H - Tp - B) * v / top
        x = L + i * bw + bw * 0.16
        out.append(f'<rect x="{x:.1f}" y="{H - B - h:.1f}" width="{bw * 0.68:.1f}" height="{max(h, 0.5):.1f}" rx="3" style="fill:{color}" data-tip="<b>{lab}</b><br>{nf(v, dec)} {unit}"/>')
        out.append(f'<text x="{x + bw * 0.34:.1f}" y="{H - 8}" text-anchor="middle">{lab}</text>')
    out.append("</svg>")
    return "".join(out)


def _sport_speed(gn, x):
    d = x[x.dist_m > 0]
    if not len(d):
        return None
    dist, sec = d.dist_m.sum(), d.dur_s.sum()
    if gn in ("Rad", "Wandern", "Gehen"):
        return nf(dist / sec * 3.6, 1), _("Ø Geschwindigkeit in km/h", "average speed in km/h")
    if gn == "Schwimmen":
        return pace_s(sec / 60 / (dist / 100)), _("min pro 100 m", "min per 100 m")
    if gn == "Rudern":
        return pace_s(sec / 60 / (dist / 500)), _("min pro 500 m", "min per 500 m")
    return None


def focus_sections(M):
    a, end, year = M["a"], pd.Timestamp(M["end"]), M["year"]
    nmon = end.month if end.year == year else 12
    out = []
    for idx, gn in enumerate(M["focus"]):
        x = a[a.grp == gn]
        n, h, km, elev = len(x), x.dur_s.sum() / 3600, x.km.sum(), x.elev.sum()
        share = h / M["hours"] * 100
        main = M["focus_main"] and idx == 0
        title = _(f"Dein Hauptsport: {disp(gn)}", f"Your main sport: {disp(gn)}") if main else _(f"Auch wichtig: {disp(gn)}", f"Also important: {disp(gn)}")
        sub = _(f"{n} Einheiten und {nf(h, 1)} Stunden, das sind {nf(share)} % deiner Bewegungszeit.", f"{n} activities and {nf(h, 1)} hours, that is {nf(share)} % of your active time.")
        big = [tile(str(n), _("Einheiten", "activities")), tile(nf(h, 1), _("Stunden", "hours")), tile(hms(x.dur_s.mean()), _("Ø Dauer pro Einheit", "average duration per activity"), ' style="font-size:clamp(18px,15cqw,34px)"')]
        if km >= 1:
            big.append(tile(nf(km, 1), _("Kilometer", "kilometers")))
        if elev >= 1:
            big.append(tile(nf(elev), _("Höhenmeter", "meters of ascent")))
        sp = _sport_speed(gn, x)
        if sp:
            big.append(tile(sp[0], sp[1]))
        hr = x.avg_hr[x.avg_hr > 0].mean()
        if not pd.isna(hr):
            big.append(tile(nf(hr), _("Ø Puls in bpm", "average heart rate in bpm")))
        mh = x.groupby("month").dur_s.sum().reindex(range(1, nmon + 1), fill_value=0) / 3600
        best_m = int(mh.idxmax())
        none_m = [m for m in mh.index if mh[m] == 0]
        take_m = _(f"Am meisten {disp(gn)} gab es im {MONTHS[best_m - 1]} ({nf(mh[best_m], 1)} Stunden).", f"You did the most {disp(gn)} in {MONTHS[best_m - 1]} ({nf(mh[best_m], 1)} hours).")
        if none_m and len(none_m) < nmon:
            take_m += _(f" Im {_join_months(none_m)} gab es keine Einheit.", f" There was no activity in {_join_months(none_m)}.")
        wdn = x.groupby("wd").size().reindex(range(7), fill_value=0)
        td = int(wdn.idxmax())
        take_w = _(f"Am häufigsten machst du {disp(gn)} am {WD_L[td]} ({int(wdn[td])} von {n} Einheiten).", f"You most often do {disp(gn)} on {WD_L[td]} ({int(wdn[td])} of {n} activities).")
        rec_t = []
        lg = x.loc[x.dur_s.idxmax()]
        rec_t.append(tile(hms(lg.dur_s) + " h", _(f"Längste Einheit, {dstr(lg.start)}", f"Longest activity, {dstr(lg.start)}"), ' style="font-size:clamp(18px,15cqw,34px)"'))
        if km >= 1:
            fr = x.loc[x.km.idxmax()]
            rec_t.append(tile(nf(fr.km, 1) + " km", _(f"Weiteste Einheit, {dstr(fr.start)}", f"Longest distance, {dstr(fr.start)}")))
        if x.load.notna().any():
            hd = x.loc[x.load.idxmax()]
            rec_t.append(tile(nf(hd.load), _(f"Höchste Trainingslast, {dstr(hd.start)}", f"Highest training load, {dstr(hd.start)}")))
        else:
            hd = x.loc[x.cal.idxmax()]
            rec_t.append(tile(nf(hd.cal) + " kcal", _(f"Meiste Kalorien, {dstr(hd.start)}", f"Most calories, {dstr(hd.start)}")))
        col = SPORT_COL.get(gn, "#6a6a6a")
        sid = "hauptsport" if idx == 0 else f"hauptsport{idx + 1}"
        mlab = [MON_S[m - 1] for m in mh.index]
        wlab = [w[:2] if LANG == "de" else w[:3] for w in WD_L]
        out.append(
            f'<section id="{sid}" class="focus" data-nav="{disp(gn)}">\n'
            f'  <div class="sec-k">00 · {_("Dein Hauptsport", "Your main sport") if main else _("Weiterer Sport", "Another sport")}</div>\n  <h2>{title}</h2>\n  <p class="sub">{sub}</p>\n'
            f'  <div class="card"><div class="big" style="margin-top:0">{"".join(big)}</div></div>\n'
            f'  <div class="cols" style="margin-top:14px">\n'
            f'    <div class="card"><div class="row-h"><h3>{_("Stunden je Monat", "Hours per month")}</h3></div>{_bars_svg(mh.tolist(), mlab, col, _("Stunden", "hours"), _("Stunden je Monat", "Hours per month"))}<div class="take">{P(take_m)}</div></div>\n'
            f'    <div class="card"><div class="row-h"><h3>{_("Einheiten je Wochentag", "Activities per weekday")}</h3></div>{_bars_svg([int(v) for v in wdn], wlab, col, _("Einheiten", "activities"), _("Einheiten je Wochentag", "Activities per weekday"), 0)}<div class="take">{P(take_w)}</div></div>\n'
            f'  </div>\n'
            f'  <div class="card" style="margin-top:14px"><div class="row-h"><h3>{_("Bestwerte", "Personal bests")}</h3></div><div class="big" style="margin-top:0">{"".join(rec_t)}</div></div>\n'
            f'</section>')
    return "\n".join(out)


def _names(idx):
    idx = list(idx)
    w = _(" und ", " and ")
    return w.join(idx) if len(idx) <= 2 else ", ".join(idx[:-1]) + w + idx[-1]


def _join_months(ms):
    n = [MONTHS[m - 1] for m in ms]
    return _names(n)


def _join_counts(c):
    return _names([str(x) for x in c])


def _plan_lower(M):
    r = M["runs"]
    pl = r[(r.date >= M["plan"][0]) & (r.date <= M["plan"][1])]
    return len(pl) >= 3 and (pl.avg_hr >= 160).mean() + 0.15 < (r.avg_hr >= 160).mean()


def _hero_note(M):
    g = M["g"]
    run_km = float(g.km.get("Laufen", 0))
    if run_km >= 20:
        others = g.drop("Laufen", errors="ignore").sort_values("km", ascending=False)
        others = others[others.km > 20].head(2)
        txt = _(f"Davon sind {nf(run_km, 1)} km Laufen.", f"Of this, {nf(run_km, 1)} km are running.")
        if len(others):
            txt += _(" Größte weitere Posten: ", " Biggest other items: ") + _(" und ", " and ").join(f"{disp(i)} ({nf(x.km)} km)" for i, x in others.iterrows()) + "."
    else:
        top = g.sort_values("km", ascending=False)
        top = top[top.km > 20].head(3)
        if not len(top):
            return ""
        txt = _("Größte Posten: ", "Biggest items: ") + _(" und ", " and ").join(f"{disp(i)} ({nf(x.km)} km)" for i, x in top.iterrows()) + "."
    return f'<p class="note">{txt}</p>'



# ----------------------------------------------------------------------------------------
# Rendern
# ----------------------------------------------------------------------------------------
EN_HTML = [
    ('<html lang="de">', '<html lang="en">'),
    ("Persönlicher Sport- und Lifestyle-Jahresrückblick @@YEAR@@ aus Garmin-Daten im Stil von Spotify Wrapped. Dunkles Design mit einer Akzentfarbe: Sportarten-Mix, Effizienz, Cardiac Drift, Training Effect, Herzfrequenzzonen, Schlaf, Body Battery, Heatmap, Rekorde, Sportler-Archetyp und Empfehlungen.",
     "Personal sports and lifestyle year in review @@YEAR@@ from Garmin data: sport mix, efficiency, cardiac drift, Training Effect, heart-rate zones, sleep, Body Battery, heatmap, records, athlete profile and recommendations."),
    ("01 · Die großen Zahlen", "01 · The big numbers"), ("02 · Jahresverlauf", "02 · Year in months"), ("03 · Fitness und Effizienz", "03 · Fitness and efficiency"),
    ("04 · Belastung und Intensität", "04 · Load and intensity"), ("05 · Versteckte Muster", "05 · Hidden patterns"), ("06 · Regeneration und Alltag", "06 · Recovery and everyday life"),
    ("07 · Highlights und Rekorde", "07 · Highlights and records"), ("08 · Dein Sportler-Profil", "08 · Your athlete profile"), ("09 · Empfehlungen für 2027", "09 · Recommendations for 2027"),
    (">Sportarten<", ">Sports<"), (">Jahresverlauf<", ">Year<"), (">Belastung<", ">Load<"), (">Muster<", ">Patterns<"), (">Erholung<", ">Recovery<"),
    (">Rekorde<", ">Records<"), (">Profil<", ">Profile<"), (">Ausblick<", ">Outlook<"),
    ("Anteil harter Läufe (Ø Puls ab 160) je Monat", "Share of hard runs (avg HR 160+) per month"), ("Anteil nach Sportart", "Share by sport"),
    ("Body Battery: Aufladung pro Tag (Monatsmittel)", "Body Battery: recharge per day (monthly average)"),
    ("Cardiac Drift: Hält dein Puls bei gleichem Tempo?", "Cardiac drift: does your heart rate hold at the same pace?"),
    ("Datengrundlage", "Data basis"), ("Effizienz je Quartal", "Efficiency per quarter"),
    ("Größte Pausen zwischen zwei aktiven Tagen", "Longest breaks between two active days"),
    ("Heatmap: Wochentag und Tageszeit", "Heatmap: weekday and time of day"), ("Herzfrequenzzonen deiner Läufe", "Heart-rate zones of your runs"),
    ("Jeder Lauf ab 5 km: Pace über das Jahr", "Every run of 5 km or more: pace over the year"), 
    ("Konstanz und Einbrüche", "Consistency and dips"), ("Lockere Läufe (Ø Puls 140 bis 155)", "Easy runs (avg HR 140 to 155)"), ("Monatsvolumen", "Monthly volume"),
    ("Schlaf vor dem Lauf", "Sleep before the run"), ("Schlafscore je Monat", "Sleep score per month"), ("Trainingslast je Monat", "Training load per month"),
    ("VO₂max (Laufen)", "VO₂max (running)"), ("Wann läufst du am effizientesten?", "When do you run most efficiently?"), ("Wie die Einheiten wirken", "How your activities work"),
    ("Wochenstress", "Weekly stress"), ("Woche mit Einheiten", "Week with activities"), ("Woche ohne Einheit", "Week without activity"),
    ("Zone 1 und 2 (locker)", "Zones 1 and 2 (easy)"), ("Zone 3 (mittel)", "Zone 3 (medium)"), ("Zone 4 und 5 (hart)", "Zones 4 and 5 (hard)"),
    ("Ø Puls unter 150", "Avg HR below 150"), ("150 bis 159", "150 to 159"), ("160 und mehr", "160 and more"),
    (">Zählt<", ">Count<"), ("<th>Tage</th>", "<th>Days</th>"),
    (">Einheiten<", ">Activities<"), (">Stunden<", ">Hours<"), (">Zeit<", ">Time<"),
    ('aria-label="Anteil der Zeit in Herzfrequenzzonen je Quartal"', 'aria-label="Share of time in heart-rate zones per quarter"'),
    ('aria-label="Anteil harter Läufe pro Monat"', 'aria-label="Share of hard runs per month"'),
    ('aria-label="Body-Battery-Aufladung je Monat"', 'aria-label="Body Battery recharge per month"'),
    ('aria-label="Donut der Sportarten"', 'aria-label="Donut chart of sports"'), ('aria-label="Effizienz nach Tageszeit"', 'aria-label="Efficiency by time of day"'),
    ('aria-label="Gestapeltes Monatsdiagramm"', 'aria-label="Stacked monthly chart"'), ('aria-label="Heatmap Wochentag mal Tageszeit"', 'aria-label="Heatmap of weekday by time of day"'),
    ('aria-label="Kapitel"', 'aria-label="Chapters"'), ('aria-label="Messgröße"', 'aria-label="Measure"'),
    ('aria-label="Pace der Läufe über das Jahr, getönt nach Herzfrequenz"', 'aria-label="Pace of runs over the year, tinted by heart rate"'),
    ('aria-label="Schlafscore je Monat mit Schlafdauer"', 'aria-label="Sleep score per month with sleep duration"'), ('aria-label="Sportart"', 'aria-label="Sport"'),
    ('aria-label="Trainingslast je Monat"', 'aria-label="Training load per month"'), ('aria-label="VO2max-Verlauf"', 'aria-label="VO2max trend"'),
    ('aria-label="Wochenstress"', 'aria-label="Weekly stress"'), ('aria-label="Cardiac Drift ausgewählter Läufe"', 'aria-label="Cardiac drift of selected runs"'),
]
EN_JS = [
    ("const MON=['Jan','Feb','Mär','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez'];", "const MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];"),
    ("const WD=['Mo','Di','Mi','Do','Fr','Sa','So'];", "const WD=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];"),
    ("['Montag','Dienstag','Mittwoch','Donnerstag','Freitag','Samstag','Sonntag']", "['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday']"),
    ("<tr><th>Sportart</th><th>Einheiten</th><th>Stunden</th><th>km</th><th>Höhenm.</th><th>kcal</th><th>Anteil</th></tr>", "<tr><th>Sport</th><th>Activities</th><th>Hours</th><th>km</th><th>Elev. m</th><th>kcal</th><th>Share</th></tr>"),
    ("<tr><th>Quartal</th><th>Läufe</th><th>Pace</th><th>Ø bpm</th><th>m/Schlag</th></tr>", "<tr><th>Quarter</th><th>Runs</th><th>Pace</th><th>Avg bpm</th><th>m/beat</th></tr>"),
    ("<tr><th>Quartal</th><th>Läufe</th><th>Pace</th><th>Ø bpm</th></tr>", "<tr><th>Quarter</th><th>Runs</th><th>Pace</th><th>Avg bpm</th></tr>"),
    ("<tr><th>Lauf</th><th>Pace 1. / 2. Hälfte</th><th>Puls 1. / 2. Hälfte</th><th>Drift</th></tr>", "<tr><th>Run</th><th>Pace 1st / 2nd half</th><th>HR 1st / 2nd half</th><th>Drift</th></tr>"),
    ("* Tempo bewusst gesteigert, daher nicht als Drift lesbar.", "* Pace was raised deliberately, so this is not readable as drift."),
    ("Grenze gut gekoppelt", "Good-coupling limit"),
    ("': stärkster Tag ist <b>'", "': busiest day is <b>'"), ("'</b>, stärkstes Zeitfenster <b>'", "'</b>, busiest time slot <b>'"),
    ("min/km (schneller = oben)", "min/km (faster = up)"),
    ("Läufe bei Ø 160+ bpm", "runs at avg 160+ bpm"), ("% der ${rs.length}", "% of the ${rs.length}"),
    ("<b>Woche ab ", "<b>Week of "), ("<br>Last ${", "<br>Load ${"), ("Ø aerob ${nf(m.ae,1)}, anaerob", "Avg aerobic ${nf(m.ae,1)}, anaerobic"),
    ("h Schlaf${", "h sleep${"), ("Score Ø ", "Avg score "), ("'<br>Ruhepuls '", "'<br>Resting HR '"), ("<br>${s.n} Nächte", "<br>${s.n} nights"),
    (" Punkte Aufladung pro Tag<br>${r.n} Tage", " points recharged per day<br>${r.n} days"), ("Punkte pro Tag, Monatsmittel", "Points per day, monthly average"),
    ("1. Hälfte ", "1st half "), ("2. Hälfte ", "2nd half "), (" % der Zeit", " % of time"),
    ("<th>Einheiten</th>", "<th>Activities</th>"), ("<th>Läufe</th>", "<th>Runs</th>"),
    ("'Morgens (<11)'", "'Morning (<11)'"), ("'Mittags (11-15)'", "'Midday (11-15)'"), ("'Nachmittags (15-18)'", "'Afternoon (15-18)'"), ("'Abends (18+)'", "'Evening (18+)'"),
    ("'Morgens'", "'Morning'"), ("'Mittags'", "'Midday'"), ("'Nachm.'", "'Aft.'"), ("'Abends'", "'Evening'"),
    ("'Zone 1 und 2'", "'Zones 1 and 2'"), ("'Zone 4 und 5'", "'Zones 4 and 5'"),
    ("'Alle'", "'All'"), ("'Jahr'", "'Year'"),
    ("'Einheiten'", "'Activities'"), ("'Stunden'", "'Hours'"),
    (" Einheiten", " activities"), ("Einheiten, ", "activities, "), (" Stunden", " hours"), (" Läufe", " runs"), ("m/Schlag", "m/beat"), ("Ø ", "avg "), (" Uhr", ""),
]
SPORT_EN = {"Laufen": "Running", "Gehen": "Walking", "Wandern": "Hiking", "Kraft": "Strength", "Rad": "Cycling", "Sonstige": "Other", "Schwimmen": "Swimming",
            "Yoga": "Yoga", "Rudern": "Rowing", "Wintersport": "Snowsports", "Racket": "Racket", "Cardio": "Cardio"}


def translate_template(html: str) -> str:
    i = html.index("<script>")
    head, js = html[:i], html[i:]
    for de, en in sorted(EN_HTML, key=lambda x: -len(x[0])):
        head = head.replace(de, en)
    for de, en in EN_JS:  # Reihenfolge ist gewollt: spezifisch vor allgemein
        js = js.replace(de, en)
    for de, en in SPORT_EN.items():
        js = re.sub(rf"(?<![A-Za-zÄÖÜäöüß]){de}(?![A-Za-zÄÖÜäöüß])", en, js)
    return head + js


def render(T, D, name):
    html = TEMPLATE.read_text(encoding="utf-8")
    if LANG == "en":
        html = translate_template(html)
    html = html.replace("2027", str(D["year"] + 1))
    html = html.replace("@@DATA@@", json.dumps(D, ensure_ascii=False, separators=(",", ":"), default=str))
    html = html.replace("@@YEAR@@", str(D["year"]))
    html = html.replace("@@TITLE@@", f"Garmin Wrapped {D['year']}")
    for k, v in T.items():
        html = html.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{(\w+)\}\}", html)
    for k in set(left):
        html = html.replace("{{" + k + "}}", "")
    return html, sorted(set(left))


def probe(client):
    """Zeigt die Struktur je eines Beispieldatensatzes, damit Feldnamen bei Bedarf angepasst werden können."""
    def shape(o, d=0, key=""):
        pad = "  " * d
        if isinstance(o, dict):
            for k, v in list(o.items())[:60]:
                if isinstance(v, (dict, list)) and d < 3:
                    print(f"{pad}{k}:")
                    shape(v, d + 1, k)
                else:
                    print(f"{pad}{k}: {str(v)[:60]}")
        elif isinstance(o, list) and o:
            print(f"{pad}[{len(o)} Einträge] erster Eintrag:")
            shape(o[0], d + 1)
    today = dt.date.today()
    y = today - dt.timedelta(days=3)
    acts = client.search_activities(start=0, limit=3)
    print("== Aktivitätsliste"); shape(acts)
    if acts:
        aid = acts[0]["activityId"]
        for label, path in (("Zonen", f"/activity-service/activity/{aid}/hrTimeInZones"), ("Runden", f"/activity-service/activity/{aid}/splits")):
            try:
                print("==", label); shape(client.get(path))
            except Exception as e:  # noqa: BLE001
                print(f"   nicht verfügbar: {e}")
        print("== Aktivitätsdetail"); shape((client.get_activity(aid) or {}).get("summaryDTO", {}))
    print("== Schlaf"); shape(client.get_daily_sleep_summaries(y - dt.timedelta(days=2), y))
    print("== HRV"); shape(client.get_daily_hrv_summaries(y - dt.timedelta(days=2), y))
    print("== Body Battery"); shape(client.get_daily_body_battery(y - dt.timedelta(days=2), y))
    print("== Stress"); shape(client.get_daily_stress(y - dt.timedelta(days=2), y))
    print("== Fitness-Alter"); shape(client.get_fitness_age(y))


def main():
    ap = argparse.ArgumentParser(description="Garmin Wrapped als HTML-Datei erzeugen")
    ap.add_argument("--year", type=int, default=dt.date.today().year)
    ap.add_argument("--language", choices=["de", "en"], default="de", help="Sprache des Berichts: de (Deutsch) oder en (Englisch)")
    ap.add_argument("--name", default="", help="Name, der oben im Rückblick steht")
    ap.add_argument("--out", default=None, help="Ausgabedatei (Standard: garmin_wrapped_<Jahr>.html)")
    ap.add_argument("--cache", default="garmin_cache")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--plan-start")
    ap.add_argument("--plan-end")
    ap.add_argument("--drift-min-km", type=float, default=8.0)
    ap.add_argument("--drift-max", type=int, default=8)
    args = ap.parse_args()

    set_language(args.language)
    today = dt.date.today()
    end = min(today, dt.date(args.year, 12, 31))
    plan = (pd.Timestamp(args.plan_start), pd.Timestamp(args.plan_end)) if args.plan_start and args.plan_end else None

    client = None
    if not args.offline:
        try:
            client, _auth, _key = make_client()
        except ImportError:
            sys.exit("Paket fehlt: pip install garmin-connect-personal-api-python (Python 3.12+)")
        except Exception as e:  # noqa: BLE001
            sys.exit(f"Anmeldung fehlgeschlagen: {e}\nPersonal API Key setzen: GARMIN_PERSONAL_API_KEY oder ~/.config/garmin/connect-personal-api-key")
    if args.probe:
        if client is None:
            sys.exit("--probe braucht eine Verbindung (nicht mit --offline).")
        probe(client)
        return

    src = Source(Path(args.cache), client, refresh=args.refresh)
    try:
        raw = fetch_all(src, args.year, end, args) if client is not None else _from_cache(src, args.year, end, args)
    except Exception as e:  # noqa: BLE001
        if "401" in str(e):
            sys.exit("Token abgelehnt (401). Neuen Token holen: PersonalApiAuthenticator().obtain_token(key, force_refresh=True) und erneut starten.")
        raise
    if not raw.get("activities"):
        sys.exit("Keine Aktivitäten gefunden. Jahr, Key und (bei --offline) Cache prüfen.")

    a, M, D = analyse(raw, args.year, end, plan)
    T = texts(M, D, args.name, args)
    html, unfilled = render(T, D, args.name)
    out = Path(args.out or f"garmin_wrapped_{args.year}.html")
    out.write_text(html, encoding="utf-8")

    log(f"\nFertig: {out.resolve()}")
    log("Abschnitte mit Daten:", ", ".join(k for k, v in [("Läufe/Effizienz", len(D["quarters"])), ("Training Effect", len(D["tem"])), ("Herzfrequenzzonen", len(D["zq"])),
                                                           ("Cardiac Drift", len(D["drift"])), ("VO2max", len(D["vo2"])), ("Schlaf", len(D["sm"])), ("Body Battery", D["bb"]),
                                                           ("Stress", len(D["stress"])), ("Fitness-Alter", D["fa"])] if v))
    if unfilled:
        log("Hinweis: leere Platzhalter:", ", ".join(unfilled))


def _from_cache(src, year, end, args):
    """Rekonstruiert die Rohdaten allein aus dem Cache (--offline)."""
    class Fake:  # liefert nur gecachte Dateien; alles andere gilt als nicht vorhanden
        pass
    src.client = None
    start = dt.date(year, 1, 1)
    raw = {"activities": []}
    page = 0
    while True:
        part = src.cached(f"activities:{year}:{page}", lambda: None)
        if not part:
            break
        raw["activities"] += part
        page += 1
    runs = [x for x in raw["activities"] if norm_type((x.get("activityType") or {}).get("typeKey")) == "running"]
    raw["zones"] = {}
    for x in runs:
        listed = [x.get(f"hrTimeInZone_{i}") for i in range(1, 6)]
        if all(v is not None for v in listed):
            raw["zones"][x["activityId"]] = [float(v) for v in listed]
            continue
        z = src.cached(f"zones:{x['activityId']}", lambda: None)
        if isinstance(z, list) and z:
            by = {int(i.get("zoneNumber", 0)): num(i.get("secsInZone")) or 0 for i in z}
            raw["zones"][x["activityId"]] = [by.get(i, 0.0) for i in range(1, 6)]
    raw["splits"] = {x["activityId"]: s for x in runs if (s := src.cached(f"fitlaps:{x['activityId']}", lambda: None))}
    for key, k2 in (("sleep", "sleep"), ("bb", "bb"), ("stress", "stress")):
        step = 28 if key == "stress" else 31
        raw[key] = []
        for a_, _b in chunks(start, end, step):
            raw[key] += src.cached(f"{k2}:{a_}", lambda: None) or []
    raw["hrv"] = [src.cached(f"hrv:{a_}", lambda: None) for a_, _b in chunks(start, end, 28)]
    raw["vo2"] = src.cached(f"vo2:{year}", lambda: None)
    raw["fitness_age"] = src.cached(f"fitnessage:{end}", lambda: None)
    return raw


if __name__ == "__main__":
    main()
