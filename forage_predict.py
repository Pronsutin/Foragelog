"""Forage Log predictions on the home server (used by the desktop widget).

The same calculations as the app's "Now" tab (app/index.html), in Python:
  * weather per location from Open-Meteo, cached in <data>/weather.json
  * rain over the previous 14 days, mean temperature over the previous 7 days
  * per-species profiles (season, rain, temperature), finds weighted by distance
  * a score per (place, species) - the "best bets"
Keep the numbers here in step with the JavaScript when changing either.
"""
import datetime as dt
import json
import math
import os
import threading
import time
import urllib.request

DAILY = "daily=precipitation_sum,temperature_2m_mean,temperature_2m_max,temperature_2m_min&timezone=auto"
OTHER_LOC = "def-l-other"


# ---------------------------------------------------------------- dates
def d(s):
    return dt.date.fromisoformat(s)


def doy(s):
    return d(s).timetuple().tm_yday


def doy_label(n):
    t = dt.date(2023, 1, 1) + dt.timedelta(days=math.floor(n + 0.5) - 1)
    return f"{t.day}.{t.month}."


def add_days(s, n):
    return (d(s) + dt.timedelta(days=n)).isoformat()


# ---------------------------------------------------------------- weather
class Weather:
    """Daily rain (mm) and mean temperature (°C) per location, kept up to date in the background."""

    def __init__(self, data_dir, get_records):
        self.path = data_dir / "weather.json"
        self.get_records = get_records
        self.lock = threading.Lock()
        self.status = "starting"
        try:
            self.w = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.w = {}

    def days(self, loc_id):
        return (self.w.get(loc_id) or {}).get("days") or {}

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.w), encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def _get(url, timeout=60):
        last = None
        for attempt in range(3):
            if attempt:
                time.sleep(2 * attempt)
            try:
                with urllib.request.urlopen(url, timeout=timeout) as r:
                    return json.loads(r.read())
            except Exception as e:  # network trouble: retry a couple of times
                last = e
        raise last

    @staticmethod
    def _rows(js):
        dd = (js or {}).get("daily") or {}
        out = []
        for i, date in enumerate(dd.get("time") or []):
            def val(k):
                a = dd.get(k)
                return a[i] if a and i < len(a) else None
            t = val("temperature_2m_mean")
            if t is None and val("temperature_2m_max") is not None and val("temperature_2m_min") is not None:
                t = (val("temperature_2m_max") + val("temperature_2m_min")) / 2
            out.append((date, val("precipitation_sum"), t))
        return out

    def _archive(self, L, st, a, b):
        if a > b:
            return
        js = self._get(f"https://archive-api.open-meteo.com/v1/archive?latitude={L['lat']}&longitude={L['lon']}"
                       f"&start_date={a}&end_date={b}&{DAILY}", 90)
        last_good = None
        for date, p, t in self._rows(js):
            if p is None and t is None:
                continue
            st["days"][date] = [p, t]
            if p is not None:
                last_good = date
        if not st.get("archFrom") or a < st["archFrom"]:
            st["archFrom"] = a
        if last_good and (not st.get("archUntil") or last_good > st["archUntil"]):
            st["archUntil"] = last_good
        if not st.get("archUntil"):
            st["archUntil"] = add_days(a, -1)

    def refresh(self):
        rec = self.get_records()
        finds = [f for f in rec["finds"] if not f.get("deleted")]
        locs = [L for L in rec["locations"] if not L.get("deleted") and has_coords(L)]
        today = dt.date.today().isoformat()
        failed = []
        for L in locs:
            with self.lock:
                st = self.w.get(L["id"]) or {}
            try:
                coord = f"{L['lat']:.3f},{L['lon']:.3f}"
                if st.get("coord") != coord:
                    st = {"coord": coord, "days": {}}
                st.setdefault("days", {})
                if not st.get("fcAt") or time.time() - st["fcAt"] > 3 * 3600 or st.get("fcDay") != today:
                    js = self._get(f"https://api.open-meteo.com/v1/forecast?latitude={L['lat']}&longitude={L['lon']}"
                                   f"&past_days=16&forecast_days=7&{DAILY}", 30)
                    for date, p, t in self._rows(js):
                        if not st.get("archUntil") or date > st["archUntil"]:
                            st["days"][date] = [p, t]
                    st["fcAt"], st["fcDay"] = time.time(), today
                arch_end = add_days(today, -6)
                if not st.get("archUntil"):
                    self._archive(L, st, add_days(arch_end, -365), arch_end)
                elif st["archUntil"] < arch_end:
                    self._archive(L, st, add_days(st["archUntil"], 1), arch_end)
                earliest = add_days(today, -365 * 5 - 30)
                for f in finds:
                    if f.get("locationId") == L["id"] and add_days(f["date"], -30) < earliest:
                        earliest = add_days(f["date"], -30)
                earliest = max(earliest, "1950-01-01")
                for _ in range(80):
                    if not (st.get("archFrom") and st["archFrom"] > earliest):
                        break
                    b = add_days(st["archFrom"], -1)
                    a = max(add_days(b, -365), earliest)
                    self._archive(L, st, a, b)
                    time.sleep(.5)
                st.pop("err", None)
            except Exception as e:
                st["err"] = str(e)[:200]
                failed.append(L.get("name", "?"))
            with self.lock:
                self.w[L["id"]] = st
                self._save()
            time.sleep(.5)
        self.status = (f"weather failed for {', '.join(failed)}" if failed else "weather up to date") + \
            f" ({time.strftime('%d.%m. %H:%M')})"

    def keep_fresh(self):
        def loop():
            time.sleep(5)
            while True:
                try:
                    self.refresh()
                except Exception as e:
                    self.status = f"weather update failed: {e}"
                time.sleep(3 * 3600)
        threading.Thread(target=loop, daemon=True).start()


# ---------------------------------------------------------------- the model (mirrors app/index.html)
def has_coords(L):
    return isinstance(L.get("lat"), (int, float)) and isinstance(L.get("lon"), (int, float))


def km_between(a, b):
    if not a or not b:
        return None
    if a["id"] == b["id"]:
        return 0
    if not (has_coords(a) and has_coords(b)):
        return None
    R, rad = 6371, math.radians
    d_la, d_lo = rad(b["lat"] - a["lat"]), rad(b["lon"] - a["lon"])
    h = math.sin(d_la / 2) ** 2 + math.cos(rad(a["lat"])) * math.cos(rad(b["lat"])) * math.sin(d_lo / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def dist_weight(km):
    if km is None:
        return .3
    if km <= 75:
        return 1
    if km <= 200:
        return .5
    if km <= 400:
        return .2
    return .05


def wquant(pairs, q):
    a = sorted(pairs, key=lambda x: x[0])
    tot = sum(w for _, w in a)
    cum = 0
    for v, w in a:
        cum += w
        if cum >= q * tot - 1e-9:
            return v
    return a[-1][0]


def band_score(v, q):
    if v is None or not q or q["n"] < 3:
        return .5, None
    if q["p25"] <= v <= q["p75"]:
        return 1, True
    if q["p10"] <= v <= q["p90"]:
        return .75, "near"
    span = max(1, q["p90"] - q["p10"])
    dist = q["p10"] - v if v < q["p10"] else v - q["p90"]
    return max(.05, .5 - .5 * dist / span), False


def season_score(day, s):
    if s["p10"] <= day <= s["p90"]:
        return 1
    if s["min"] <= day <= s["max"]:
        return .7
    dist = s["min"] - day if day < s["min"] else day - s["max"]
    return .35 * (1 - dist / 15) if dist <= 14 else 0


class Model:
    def __init__(self, records, weather):
        live = lambda c: [r for r in records.get(c, []) if not r.get("deleted")]
        self.locs = {L["id"]: L for L in records.get("locations", [])}
        self.conts = {c["id"]: c for c in records.get("containers", [])}
        self.species = live("species")
        self.sp_by_id = {s["id"]: s for s in records.get("species", [])}
        self.finds = live("finds")
        self.records = live("records")
        self.live_locs = live("locations")
        self.weather = weather
        self._tally = {}
        self._feat = {}

    # what a find contains (new per-container format, or the old items+mix format)
    def loads(self, f):
        if f.get("loads") is not None:
            return f["loads"]
        out, mix = [], f.get("mix") or []
        for it in f.get("items") or []:
            k = max(1, math.ceil(it["n"]))
            for _ in range(k):
                out.append({"c": it["c"], "mix": [{"s": m["s"], "p": m["p"] * it["n"] / k} for m in mix]})
        return out

    def tally(self, f):
        if f["id"] not in self._tally:
            t = {}
            for L in self.loads(f):
                v = (self.conts.get(L.get("c")) or {}).get("liters", 0)
                for m in L.get("mix") or []:
                    if m.get("p", 0) > 0:
                        t[m["s"]] = t.get(m["s"], 0) + v * m["p"] / 100
            self._tally[f["id"]] = t
        return self._tally[f["id"]]

    def has_species(self, f, sid):
        return self.tally(f).get(sid, 0) > 0

    def features(self, loc_id, date):
        key = (loc_id, date)
        if key in self._feat:
            return self._feat[key]
        w = self.weather.days(loc_id)
        res = None
        if w:
            p = np_ = t = nt = 0
            for i in range(14):
                x = w.get(add_days(date, -i))
                if x and x[0] is not None:
                    p += x[0]; np_ += 1
            for i in range(7):
                x = w.get(add_days(date, -i))
                if x and x[1] is not None:
                    t += x[1]; nt += 1
            if np_ >= 10 and nt >= 5:
                res = {"rain": p * 14 / np_, "temp": t / nt}
        self._feat[key] = res
        return res

    def forecast_rain(self, loc_id, frm, days):
        w = self.weather.days(loc_id)
        p = n = 0
        for i in range(1, days + 1):
            x = w.get(add_days(frm, i))
            if x and x[0] is not None:
                p += x[0]; n += 1
        return p if n else None

    def profiles(self, loc_id):
        here = self.locs.get(loc_id)
        P = {}
        for sp in self.species:
            doys, rains, temps, near, far = [], [], [], 0, 0
            for f in self.finds:
                if not self.has_species(f, sp["id"]):
                    continue
                w = dist_weight(km_between(here, self.locs.get(f.get("locationId")))) if here else 1
                if w >= .5:
                    near += 1
                else:
                    far += 1
                doys.append((doy(f["date"]), w))
                ft = self.features(f.get("locationId"), f["date"])
                if ft:
                    rains.append((ft["rain"], w)); temps.append((ft["temp"], w))
            if not doys:
                continue

            def q(a):
                if not a:
                    return None
                return {"p10": wquant(a, .1), "p25": wquant(a, .25), "p50": wquant(a, .5), "p75": wquant(a, .75),
                        "p90": wquant(a, .9), "n": sum(x[1] for x in a)}
            core = [x[0] for x in doys if x[1] >= .5] or [x[0] for x in doys]
            P[sp["id"]] = {"n": sum(x[1] for x in doys), "near": near, "far": far,
                           "season": {**q(doys), "min": min(core), "max": max(core)}, "rain": q(rains), "temp": q(temps)}
        return P

    def bets(self, date):
        day = doy(date)
        out = []
        for L in self.live_locs:
            if not has_coords(L):
                continue
            ft = self.features(L["id"], date)
            trips = [f for f in self.finds if f.get("locationId") == L["id"]]
            for sid, pr in self.profiles(L["id"]).items():
                if pr["n"] < 3:
                    continue
                ss = season_score(day, pr["season"])
                if ss <= 0:
                    continue
                rb, rok = band_score(ft and ft["rain"], pr["rain"])
                tb, tok = band_score(ft and ft["temp"], pr["temp"])
                hits = sum(1 for f in trips if self.has_species(f, sid))
                rate = (hits + .3) / (len(trips) + 1) if trips else .25
                score = ss * (.5 * rb + .5 * tb) * (.35 + .65 * min(1, rate * 1.6))
                out.append({"loc": L, "sid": sid, "pr": pr, "ft": ft, "rok": rok, "tok": tok,
                            "hits": hits, "trips": len(trips), "score": score})
        out.sort(key=lambda b: -b["score"])
        return [b for b in out if b["score"] > .12]


# ---------------------------------------------------------------- fun facts for the off-season slideshow
def fmt_date(s):
    x = d(s)
    return f"{x.day:02d}.{x.month:02d}.{x.year}"


def fmt_g(g):
    return f"{math.floor(g + 0.5):,}".replace(",", " ")


def r1s(x):
    v = math.floor(x * 10 + 0.5) / 10
    return str(int(v)) if v == int(v) else str(v)


def life_facts(m):
    """Mirrors lifeFacts() in app/index.html."""
    out, sp, yr, loc, hit, big = [], {}, {}, {}, {}, None
    name = lambda sid: (m.sp_by_id.get(sid) or {}).get("name", "?")
    color = lambda sid: (m.sp_by_id.get(sid) or {}).get("color") or "#888888"
    lname = lambda lid: (m.locs.get(lid) or {}).get("name", "?")
    for f in m.finds:
        t = m.tally(f); tot = sum(t.values()); y = f["date"][:4]
        for sid, l in t.items():
            x = sp.setdefault(sid, {"l": 0, "n": 0, "y": set()}); x["l"] += l; x["n"] += 1; x["y"].add(y)
        z = yr.setdefault(y, {"l": 0, "n": 0}); z["l"] += tot; z["n"] += 1
        if f.get("locationId") != OTHER_LOC:
            loc[f.get("locationId")] = loc.get(f.get("locationId"), 0) + 1
            if tot > 0:
                hit[f.get("locationId")] = hit.get(f.get("locationId"), 0) + 1
        if tot > 0 and (big is None or tot > big[1]):
            big = (f, tot, t)
    if sp:
        top = sorted(sp, key=lambda k: (-sp[k]["l"], k))[0]
        out.append({"color": color(top), "title": f"Most collected: {name(top)}",
                    "sub": f"{math.floor(sp[top]['l'] + .5)} L in {sp[top]['n']} trips · {len(sp[top]['y'])} seasons"})
    if loc:
        top = sorted(loc, key=lambda k: (-loc[k], k))[0]
        out.append({"color": "#7cc46b", "title": f"Most visited: {lname(top)}",
                    "sub": f"{loc[top]} trips · finds on {math.floor(100 * hit.get(top, 0) / loc[top] + .5)}% of them"})
    if yr:
        top = sorted(yr, key=lambda k: (-yr[k]["l"], k))[0]
        if yr[top]["l"] > 0:
            out.append({"color": "#e8a33d", "title": f"Best season: {top}", "sub": f"{math.floor(yr[top]['l'] + .5)} L in {yr[top]['n']} trips"})
    if big:
        f, tot, t = big
        main = sorted(t, key=lambda k: (-t[k], k))[0]
        out.append({"color": color(main), "title": f"Biggest haul: {r1s(tot)} L",
                    "sub": f"{fmt_date(f['date'])} · {lname(f.get('locationId'))} · mostly {name(main)}"})
    return out


def record_facts(m):
    best = {}
    for r in m.records:
        if r.get("speciesId") not in best or r.get("grams", 0) > best[r["speciesId"]].get("grams", 0):
            best[r.get("speciesId")] = r
    out = []
    for r in sorted(best.values(), key=lambda r: -r.get("grams", 0)):
        s = m.sp_by_id.get(r.get("speciesId")) or {}
        sub = " · ".join(x for x in [r.get("holder") or "", fmt_date(r["date"]) if r.get("date") else ""] if x)
        out.append({"color": s.get("color") or "#888888", "title": f"🏆 {s.get('name', '?')} {fmt_g(r.get('grams', 0))} g", "sub": sub})
    return out


def build_slides(m, next_up, prof):
    slides = []
    if next_up:
        slides.append({"color": next_up["color"], "title": f"Next up: {next_up['species']}",
                       "sub": f"from about {next_up['from']} · in {next_up['inDays']} days"})
    A = life_facts(m) + record_facts(m)
    B = [{"color": p["color"], "title": p["species"], "sub": " · ".join(x for x in [p["season"], p["rain"], p["temp"]] if x)} for p in prof]
    for i in range(max(len(A), len(B))):
        if i < len(A):
            slides.append(A[i])
        if i < len(B):
            slides.append(B[i])
    return slides


# ---------------------------------------------------------------- what the widget shows
def jround(x):
    """Round like JavaScript's Math.round (2.5 -> 3), so the server and the app show the same numbers."""
    return math.floor(x + 0.5)


def widget_summary(records, weather, n_bets=3, n_places=3):
    m = Model(records, weather)
    today = dt.date.today().isoformat()
    bets = []
    for b in m.bets(today)[:n_bets]:
        s, pr = m.sp_by_id.get(b["sid"], {}), b["pr"]
        why = [f"season {doy_label(pr['season']['p10'])}–{doy_label(pr['season']['p90'])}"]
        if b["ft"] and pr["rain"] and pr["rain"]["n"] >= 3:
            why.append(f"rain {jround(b['ft']['rain'])} mm (usual {jround(pr['rain']['p25'])}–{jround(pr['rain']['p75'])})")
        if b["ft"] and pr["temp"] and pr["temp"]["n"] >= 3:
            why.append(f"{b['ft']['temp']:.1f} °C (usual {pr['temp']['p25']:.1f}–{pr['temp']['p75']:.1f})")
        why.append(f"found here {b['hits']}/{b['trips']} trips" if b["trips"] else "no trips here yet")
        mark = lambda ok: "✓" if ok is True else "~" if ok == "near" else "✗" if ok is False else ""
        short = []
        if b["ft"]:
            short += [f"rain {jround(b['ft']['rain'])} mm {mark(b['rok'])}".strip(), f"{b['ft']['temp']:.1f} °C {mark(b['tok'])}".strip()]
        short.append(f"found {b['hits']}/{b['trips']}" if b["trips"] else "new place")
        bets.append({"species": s.get("name", "?"), "color": s.get("color") or "#888888", "place": b["loc"].get("name", "?"),
                     "score": round(min(1, b["score"]), 3), "rainOk": b["rok"], "tempOk": b["tok"], "why": " · ".join(why),
                     "short": " · ".join(short)})

    # most-visited places that have coordinates
    trips = {}
    for f in m.finds:
        trips[f.get("locationId")] = trips.get(f.get("locationId"), 0) + 1
    top = sorted((L for L in m.live_locs if has_coords(L) and L["id"] != OTHER_LOC),
                 key=lambda L: (-trips.get(L["id"], 0), L.get("name", "")))[:n_places]
    places = []
    for L in top:
        ft = m.features(L["id"], today)
        fr = m.forecast_rain(L["id"], today, 7)
        places.append({"name": L.get("name", "?"), "trips": trips.get(L["id"], 0),
                       "rain14": None if not ft else jround(ft["rain"]),
                       "temp7": None if not ft else jround(ft["temp"] * 10) / 10,
                       "rainNext7": None if fr is None else jround(fr)})

    # nothing in season: say what comes next (around the most-visited place)
    next_up = None
    if not bets and top:
        P, day = m.profiles(top[0]["id"]), doy(today)
        best = None
        for sid, pr in P.items():
            if pr["n"] < 3:
                continue
            start = pr["season"]["p10"]
            wait = (start - day) % 366
            if best is None or wait < best[0]:
                best = (wait, sid, start)
        if best:
            s = m.sp_by_id.get(best[1], {})
            next_up = {"species": s.get("name", "?"), "color": s.get("color") or "#888888", "from": doy_label(best[2]),
                       "inDays": math.floor(best[0] + .5)}

    # "what your log says" around the most-visited place (the phone widget cycles through these off-season)
    prof = []
    if top:
        P = m.profiles(top[0]["id"])
        for sid, pr in sorted(((k, v) for k, v in P.items() if v["near"]), key=lambda kv: kv[1]["season"]["p50"])[:12]:
            s = m.sp_by_id.get(sid, {})
            prof.append({"species": s.get("name", "?"), "color": s.get("color") or "#888888",
                         "season": f"{doy_label(pr['season']['p10'])}–{doy_label(pr['season']['p90'])}",
                         "rain": f"{jround(pr['rain']['p25'])}–{jround(pr['rain']['p75'])} mm" if pr["rain"] and pr["rain"]["n"] >= 3 else "",
                         "temp": f"{pr['temp']['p25']:.1f}–{pr['temp']['p75']:.1f} °C" if pr["temp"] and pr["temp"]["n"] >= 3 else "",
                         "n": pr["near"]})

    return {"date": today, "updated": time.strftime("%d.%m.%Y %H:%M"), "bets": bets, "places": places,
            "nextUp": next_up, "profiles": prof, "slides": [] if bets else build_slides(m, next_up, prof),
            "around": top[0].get("name", "") if top else "",
            "weather": weather.status, "source": "server"}
