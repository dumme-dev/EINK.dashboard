"""Rendrer e-ink-dashbordet (800x480) til PNG + rå 1-bit binærfil.

Lokalt:
    .venv\\Scripts\\python render\\dashboard.py            # skriver out/weather.png, out/calendar.png ...
    .venv\\Scripts\\python render\\dashboard.py --now 2026-12-10T14:30

Miljøvariabler:
    ICAL_URL     iCloud-kalender (webcal:// eller https://). Uten den brukes demoavtaler.
    PATH_TOKEN   lang tilfeldig streng; med --site legges filene under site/<PATH_TOKEN>/
    IMAGE_KEY    (valgfri) 64 hex-tegn; krypterer .bin-filene med AES-256-GCM
    WEATHER_LAT / WEATHER_LON  (valgfri) overstyrer posisjonen
"""

from __future__ import annotations

import argparse
import calendar as pycal
import os
import shutil
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader

sys.path.insert(0, str(Path(__file__).parent))
import data_calendar  # noqa: E402
import data_weather  # noqa: E402
import image1bit  # noqa: E402
import norsk  # noqa: E402

OSLO = ZoneInfo("Europe/Oslo")
HERE = Path(__file__).parent
ASSETS = HERE / "assets"

# Område firmwaren tegner batteriprosent i (værskjermen). Må stemme med firmware/src/main.cpp.
BATTERY_RECT = {"x": 600, "y": 232, "w": 180, "h": 20}

env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True)


# ---------------------------------------------------------------- værskjerm
def weather_context(w: dict, now: datetime, battery_preview: str | None) -> dict:
    cur = w["current"]
    desc, icon = norsk.wmo(cur["code"], cur["is_day"])
    today = now.date()
    days = w["days"]
    t0 = next((d for d in days if d["date"] == today), days[0])

    fc = []
    for i, d in enumerate(days[:7]):
        ddesc, dicon = norsk.wmo(d["code"], True)
        fc.append({
            "name": "I dag" if d["date"] == today else norsk.UKEDAGER_KORT[d["date"].weekday()],
            "icon": dicon, "desc": ddesc,
            "tmax": norsk.temp(d["tmax"]), "tmin": norsk.temp(d["tmin"]),
            "precip": norsk.num(d["precip"]),
            "rise": d["sunrise"].strftime("%H:%M"), "set": d["sunset"].strftime("%H:%M"),
        })

    # månedskalender
    weeks = []
    for wk in pycal.Calendar(firstweekday=0).monthdatescalendar(today.year, today.month):
        cells = []
        for d in wk:
            cls = []
            if d.month != today.month:
                cls.append("other")
            if d == today:
                cls.append("today")
            if d.weekday() == 6:
                cls.append("sun")
            cells.append({"day": d.day, "cls": " ".join(cls)})
        weeks.append({"num": wk[0].isocalendar()[1], "days": cells})

    return {
        "now": {
            "icon": icon, "desc": desc, "temp": norsk.temp(cur["temp"]),
            "feels": norsk.temp(cur["feels"]), "humidity": round(cur["humidity"]),
            "wind": norsk.num(cur["wind"]), "precip": norsk.num(cur["precip"]),
        },
        "sun": {
            "date": norsk.long_date(today),
            "rise": t0["sunrise"].strftime("%H:%M"), "set": t0["sunset"].strftime("%H:%M"),
            "length": norsk.duration((t0["sunset"] - t0["sunrise"]).total_seconds()),
        },
        "month": {"title": f"{norsk.MÅNEDER[today.month - 1].capitalize()} {today.year}", "weeks": weeks},
        "days": fc,
        "bat": {**BATTERY_RECT, "text": battery_preview or "", "preview": bool(battery_preview)},
        "updated": now.strftime("%H:%M"),
    }


# ---------------------------------------------------------------- ukekalender
TIME_W, COL_W, HDR_H, LANE_H, MAX_LANES, FOOTER_TOP = 44, 108, 32, 18, 3, 448
H_START, H_END = 7, 23   # rutenett 07:00–23:00 (etiketter 07–22)


def _allday_bars(events, monday: date):
    """Fordel heldagsavtaler (også flerdagers) i baner. Returnerer (bars, more, n_lanes)."""
    week_end = monday + timedelta(days=7)
    items = []
    for ev in events:
        if not ev.all_day:
            continue
        s, e = max(ev.start, monday), min(ev.end, week_end)
        if s >= e:
            continue
        items.append((ev, (s - monday).days, (e - monday).days, ev.start < monday, ev.end > week_end))
    items.sort(key=lambda t: (t[1], -(t[2] - t[1])))

    lanes: list[list[tuple[int, int]]] = []
    placed = []
    for it in items:
        _, a, b, *_ = it
        for li, lane in enumerate(lanes):
            if all(b <= x or a >= y for x, y in lane):
                lane.append((a, b))
                placed.append((it, li))
                break
        else:
            lanes.append([(a, b)])
            placed.append((it, len(lanes) - 1))

    n = len(lanes)
    show = n if n <= MAX_LANES else MAX_LANES - 1
    bars, hidden = [], [0] * 7
    top = HDR_H + 3
    for (ev, a, b, cl, cr), li in placed:
        if li >= show:
            for d in range(a, b):
                hidden[d] += 1
            continue
        cls = ("cont-l " if cl else "") + ("cont-r" if cr else "")
        bars.append({"title": ev.title, "x": TIME_W + a * COL_W + 2, "y": top + li * LANE_H,
                     "w": (b - a) * COL_W - 4, "cls": cls.strip()})
    more = [{"text": f"+{c} til", "x": TIME_W + d * COL_W + 6, "y": top + show * LANE_H + 2}
            for d, c in enumerate(hidden) if c]
    return bars, more, max(1, min(n, MAX_LANES))


def _timed_blocks(events, monday: date, grid_top: int, px_h: float):
    blocks = []
    for d in range(7):
        day = monday + timedelta(days=d)
        d0 = datetime.combine(day, time(0), OSLO)
        d1 = d0 + timedelta(days=1)
        segs = []
        for ev in events:
            if ev.all_day or ev.end <= d0 or ev.start >= d1:
                continue
            s, e = max(ev.start, d0), min(ev.end, d1)
            hs = (s - d0).total_seconds() / 3600
            he = (e - d0).total_seconds() / 3600
            # klem inn i synlig område; avtaler helt utenfor vises som liten blokk i kanten
            hs_c = min(max(hs, H_START), H_END)
            he_c = min(max(he, H_START), H_END)
            y0 = grid_top + (hs_c - H_START) * px_h
            y1 = grid_top + (he_c - H_START) * px_h
            if y1 - y0 < 15:
                if hs >= H_END:
                    y0 = y1 - 15
                else:
                    y1 = y0 + 15
            segs.append({"ev": ev, "y0": y0, "y1": y1,
                         "time": f"{ev.start.strftime('%H:%M')}–{ev.end.strftime('%H:%M')}"})
        segs.sort(key=lambda s: (s["y0"], -s["y1"]))

        # grupper overlappende avtaler og fordel i kolonner
        cluster, cl_end = [], -1.0

        def flush(cluster):
            cols_end: list[float] = []
            for s in cluster:
                for ci, ce in enumerate(cols_end):
                    if s["y0"] >= ce - 0.5:
                        cols_end[ci] = s["y1"]
                        s["col"] = ci
                        break
                else:
                    cols_end.append(s["y1"])
                    s["col"] = len(cols_end) - 1
            n = len(cols_end)
            w = (COL_W - 3) / n
            for s in cluster:
                blocks.append({
                    "title": s["ev"].title, "time": s["time"],
                    "x": round(TIME_W + d * COL_W + 2 + s["col"] * w), "y": round(s["y0"]),
                    "w": round(w), "h": max(15, round(s["y1"] - s["y0"])),
                })

        for s in segs:
            if cluster and s["y0"] >= cl_end - 0.5:
                flush(cluster)
                cluster, cl_end = [], -1.0
            cluster.append(s)
            cl_end = max(cl_end, s["y1"])
        if cluster:
            flush(cluster)
    return blocks


def calendar_context(events, now: datetime) -> dict:
    today = now.date()
    monday = today - timedelta(days=today.weekday())
    bars, more, n_lanes = _allday_bars(events, monday)
    grid_top = HDR_H + 3 + n_lanes * LANE_H + 4
    px_h = (FOOTER_TOP - grid_top) / (H_END - H_START)

    cols = []
    for d in range(7):
        day = monday + timedelta(days=d)
        cols.append({"x": TIME_W + d * COL_W, "w": COL_W, "today": day == today,
                     "label": f"{norsk.UKEDAGER_KORT[d]} {day.day}."})
    hours = [{"y": round(grid_top + (h - H_START) * px_h), "label": f"{h:02d}"}
             for h in range(H_START, H_END)]

    nowline = None
    hnow = now.hour + now.minute / 60
    if H_START <= hnow < H_END:
        nowline = {"x": TIME_W + today.weekday() * COL_W, "w": COL_W,
                   "y": round(grid_top + (hnow - H_START) * px_h)}

    thursday = monday + timedelta(days=3)  # ISO-uka "tilhører" torsdagens måned
    return {
        "L": {"time_w": TIME_W, "hdr_h": HDR_H, "lane_h": LANE_H, "grid_top": grid_top, "footer_top": FOOTER_TOP},
        "cols": cols, "hours": hours, "alldays": bars, "more": more,
        "events": _timed_blocks(events, monday, grid_top, px_h),
        "nowline": nowline,
        "footer": f"Uke {today.isocalendar()[1]} · {norsk.MÅNEDER[thursday.month - 1]} {thursday.year}",
        "updated": now.strftime("%H:%M"),
    }


# ---------------------------------------------------------------- nattskjerm
def night_context(w: dict, events, now: datetime) -> dict:
    """Vises 23–06. Om kvelden gjelder den i morgen, etter midnatt samme dag."""
    day = now.date() if now.hour < 12 else now.date() + timedelta(days=1)
    d = next((x for x in w["days"] if x["date"] == day), w["days"][-1])
    desc, icon = norsk.wmo(d["code"], True)

    d0 = datetime.combine(day, time(0), OSLO)
    d1 = d0 + timedelta(days=1)
    items = []
    for ev in events:
        if ev.all_day:
            if ev.start <= day < ev.end:
                items.append((0, "Hele dagen", ev.title))
        elif ev.start < d1 and ev.end > d0:
            t = ev.start.strftime("%H:%M") if ev.start >= d0 else "Fortsetter"
            items.append((ev.start.timestamp(), t, ev.title))
    items.sort(key=lambda t: t[0])
    shown = items[:7]
    return {
        "day_label": "I dag" if day == now.date() else "I morgen",
        "date": norsk.long_date(day),
        "icon": icon, "desc": desc,
        "tmax": norsk.temp(d["tmax"]), "tmin": norsk.temp(d["tmin"]), "precip": norsk.num(d["precip"]),
        "rise": d["sunrise"].strftime("%H:%M"), "set": d["sunset"].strftime("%H:%M"),
        "events": [{"time": t, "title": n} for _, t, n in shown],
        "more": len(items) - len(shown),
        "updated": now.strftime("%H:%M"),
    }


# ---------------------------------------------------------------- rendring
def render_pngs(pages: dict[str, str], out: Path) -> dict[str, Path]:
    from playwright.sync_api import sync_playwright

    shots = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--font-render-hinting=none"])
        page = browser.new_page(viewport={"width": 800, "height": 480}, device_scale_factor=1)
        for name, html in pages.items():
            src = out / f"_{name}.html"
            src.write_text(html, encoding="utf-8")
            page.goto(src.resolve().as_uri())
            page.evaluate("document.fonts.ready")
            shot = out / f"_{name}_gray.png"
            page.screenshot(path=str(shot), clip={"x": 0, "y": 0, "width": 800, "height": 480})
            shots[name] = shot
            src.unlink()
        browser.close()
    return shots


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out", help="mappe for PNG/BIN (standard: out)")
    ap.add_argument("--now", help="overstyr klokka, f.eks. 2026-12-10T14:30 (Oslo-tid)")
    ap.add_argument("--sample-calendar", action="store_true", help="bruk demoavtaler selv om ICAL_URL er satt")
    ap.add_argument("--production", action="store_true",
                    help="ikke tegn batteri-eksempel (firmwaren tegner det)")
    ap.add_argument("--site", help="bygg GitHub Pages-mappe her (krever PATH_TOKEN)")
    args = ap.parse_args()

    now = datetime.fromisoformat(args.now).replace(tzinfo=OSLO) if args.now else datetime.now(OSLO)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # Data
    weather = data_weather.parse_weather(data_weather.fetch_weather())
    monday = now.date() - timedelta(days=now.weekday())
    ics = None if args.sample_calendar else data_calendar.fetch_ics()
    if ics is None:
        print("Kalender: bruker demoavtaler (ICAL_URL ikke satt)")
        events = data_calendar.sample_events(monday)
    else:
        # 8 dager, så nattskjermen søndag kveld også ser mandagen
        events = data_calendar.events_between(ics, monday, monday + timedelta(days=8))
        print(f"Kalender: {len(events)} avtaler")

    pages = {
        "weather": env.get_template("weather.html").render(
            assets=ASSETS.resolve().as_uri(), g=norsk.glyph,
            **weather_context(weather, now, None if args.production else "Batteri 87 %")),
        "calendar": env.get_template("calendar.html").render(
            assets=ASSETS.resolve().as_uri(), **calendar_context(events, now)),
        "night": env.get_template("night.html").render(
            assets=ASSETS.resolve().as_uri(), g=norsk.glyph, **night_context(weather, events, now)),
    }

    key_txt = os.environ.get("IMAGE_KEY", "").strip()
    key = image1bit.parse_key(key_txt) if key_txt else None

    site_dir = None
    if args.site:
        token = os.environ.get("PATH_TOKEN", "").strip()
        if len(token) < 24:
            sys.exit("PATH_TOKEN mangler eller er for kort (minst 24 tegn)")
        site = Path(args.site)
        if site.exists():
            shutil.rmtree(site)
        site_dir = site / token
        site_dir.mkdir(parents=True)
        (site / "index.html").write_text("<!doctype html><title>.</title>", encoding="utf-8")
        (site / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
        (site / ".nojekyll").write_text("", encoding="utf-8")

    for name, gray in render_pngs(pages, out).items():
        from PIL import Image
        black = image1bit.dither(Image.open(gray))
        gray.unlink()
        png = out / f"{name}.png"
        image1bit.to_png(black).save(png, optimize=True)
        raw = image1bit.to_bin(black)
        (out / f"{name}.bin").write_bytes(raw)
        print(f"{name}: {png} + {name}.bin ({len(raw)} byte)")
        if site_dir:
            (site_dir / f"{name}.bin").write_bytes(image1bit.encrypt(raw, key) if key else raw)
            if not key:  # forhåndsvisning publiseres bare når bildene ikke er kryptert
                shutil.copy(png, site_dir / f"{name}.png")

    if site_dir:
        print(f"Pages-mappe bygget ({'kryptert' if key else 'ukryptert'})")


if __name__ == "__main__":
    main()
