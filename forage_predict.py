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

import re
from pathlib import Path

# ---------------------------------------------------------------- languages (texts come from app/i18n/<lang>.js)
_I18N = {}
DEF_EN = {"def-s-chanterelle": "Chanterelle", "def-s-funnel-chanterelle": "Funnel chanterelle", "def-s-porcini-bolete": "Porcini / bolete",
          "def-s-birch-bolete": "Birch bolete", "def-s-hedgehog": "Hedgehog", "def-s-black-trumpet": "Black trumpet", "def-s-milk-cap": "Milk cap",
          "def-s-russula": "Russula", "def-c-small-basket": "Small basket", "def-c-large-basket": "Large basket", "def-c-large-box": "Large box",
          "def-c-bag": "Bag", "def-c-imported-litres": "Litres (imported)", "def-l-other": "Other place"}


def _dict(lang):
    if lang == "en":
        return {}
    if lang not in _I18N:
        d = {}
        try:
            src = (Path(__file__).resolve().parent / "app" / "i18n" / f"{lang}.js").read_text(encoding="utf-8")
            pair = re.compile(r"""(['"])((?:\\.|(?!\1).)*)\1\s*:\s*(['"])((?:\\.|(?!\3).)*)\3""")
            for m in pair.finditer(src):
                un = lambda x: x.replace("\\'", "'").replace('\\"', '"')
                d[un(m.group(2))] = un(m.group(4))
        except OSError:
            pass
        _I18N[lang] = d
    return _I18N[lang]


def tr(lang, key, **v):
    s = _dict(lang).get(key) or key
    for k, x in v.items():
        s = s.replace("{" + k + "}", str(x))
    return s


def disp_name(rec, lang):
    if not rec:
        return "?"
    if lang != "en" and DEF_EN.get(rec.get("id")) == rec.get("name"):
        return _dict(lang).get("name:" + rec["id"]) or rec.get("name", "?")
    return rec.get("name", "?")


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


# Season: a smooth curve over the days of the year the species was found (~±12 days per find), scaled so the
# best time of year = 1. Mirrors seasonSum()/seasonScore() in app/index.html.
SEASON_SIGMA = 12


def season_sum(day, doys):
    s = 0.0
    for x, w in doys:
        dd = min(abs(day - x), 366 - abs(day - x))
        s += w * math.exp(-.5 * (dd / SEASON_SIGMA) ** 2)
    return s


def season_score(day, pr):
    return season_sum(day, pr["doys"]) / pr["cmax"]


def quant(arr, q):
    a = sorted(arr)
    if not a:
        return None
    p = (len(a) - 1) * q
    lo, hi = math.floor(p), math.ceil(p)
    return a[lo] + (a[hi] - a[lo]) * (p - lo)


# species that fruit at the same time all over Finland: where they were found doesn't matter (mirrors spSync())
SYNC_NAMES = ("pohjanmesisieni",)


def sp_sync(sp):
    if sp.get("sync") is not None:
        return bool(sp["sync"])
    return str(sp.get("name") or "").strip().lower() in SYNC_NAMES


LEARN_AT = 20
RATE_PRIOR = 2  # mirrors placeRate(): a place's hit rate is pulled towards the overall one until it has a few trips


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
        self._anom = {}
        self._learn = None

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
                w = dist_weight(km_between(here, self.locs.get(f.get("locationId")))) if here and not sp_sync(sp) else 1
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
            P[sp["id"]] = {"n": sum(x[1] for x in doys), "near": near, "far": far, "doys": doys,
                           "season": {**q(doys), "min": min(core), "max": max(core)}, "rain": q(rains), "temp": q(temps)}
            P[sp["id"]]["cmax"] = max(season_sum(dd, doys) for dd in range(1, 367, 2)) or 1
        return P

    def home_area(self):
        """Mirrors homeArea() in app/index.html: home place (or the biggest cluster) and the place to look 'around'."""
        locs = sorted((L for L in self.live_locs if has_coords(L) and L["id"] != OTHER_LOC), key=lambda L: (L.get("name", ""), L["id"]))
        if not locs:
            return {"center": None, "places": [], "around": None, "auto": True}
        trips = {}
        for f in self.finds:
            trips[f.get("locationId")] = trips.get(f.get("locationId"), 0) + 1
        home = next((L for L in self.live_locs if L.get("home") and has_coords(L) and L["id"] != OTHER_LOC), None)
        center = home
        if center is None:
            best = -1
            for L in locs:
                sc = sum(1 + trips.get(o["id"], 0) for o in locs if km_between(L, o) <= 75)
                if sc > best:
                    best, center = sc, L
        places = [o for o in locs if km_between(center, o) <= 75]
        around = home or sorted(places, key=lambda L: (-trips.get(L["id"], 0), L.get("name", "")))[0]
        return {"center": center, "places": places, "around": around, "auto": home is None}

    def is_empty(self, f):
        return not self.tally(f)

    def anomaly(self, loc_id, date):
        """How wet/warm vs the same ±10 days of every year we have weather for (0 = driest/coldest). Mirrors anomaly()."""
        key = (loc_id, date)
        if key in self._anom:
            return self._anom[key]
        ft = self.features(loc_id, date)
        res = None
        if ft:
            y0, dy, R, T = int(date[:4]), doy(date), [], []
            for y in range(y0 - 10, y0 + 1):
                for k in range(-10, 11):
                    x = self.features(loc_id, add_days(f"{y}-01-01", dy - 1 + k))
                    if x:
                        R.append(x["rain"]); T.append(x["temp"])
            pct = lambda a, v: (sum(1 for x in a if x < v) + .5 * sum(1 for x in a if x == v)) / len(a)
            if len(R) >= 40:
                res = {"rain": pct(R, ft["rain"]), "temp": pct(T, ft["temp"])}
        self._anom[key] = res
        return res

    def wx_learn(self):
        """Mirrors wxLearn(): weather counts properly only after LEARN_AT in-season empty trips."""
        if self._learn is not None:
            return self._learn
        trips = [f for f in self.finds if f.get("locationId") != OTHER_LOC]
        good = sorted(doy(f["date"]) for f in trips if not self.is_empty(f))
        lo = quant(good, .05) - 7 if good else 0
        hi = quant(good, .95) + 7 if good else 366
        in_season = [f for f in trips if lo <= doy(f["date"]) <= hi]
        empties = sum(1 for f in in_season if self.is_empty(f))
        out = {"empties": empties, "need": LEARN_AT, "on": empties >= LEARN_AT, "strength": min(1, empties / 60), "rain": None, "temp": None}
        if out["on"]:
            rows = [(self.anomaly(f["locationId"], f["date"]), not self.is_empty(f)) for f in in_season]
            rows = [r for r in rows if r[0]]
            if rows:
                allr = sum(1 for r in rows if r[1]) / len(rows)

                def bins(k):
                    b = []
                    for i in range(3):
                        rs = [r for r in rows if min(2, math.floor(r[0][k] * 3)) == i]
                        ok = sum(1 for r in rs if r[1])
                        b.append({"n": len(rs), "ok": ok, "rate": (ok + 3 * allr) / (len(rs) + 3)})
                    mx = max(x["rate"] for x in b) or 1
                    for x in b:
                        x["f"] = x["rate"] / mx
                    return b
                out["rain"], out["temp"] = bins("rain"), bins("temp")
            else:
                out["on"] = False
        self._learn = out
        return out

    @staticmethod
    def wx_factor(learn, an, rb, tb):
        if not learn["on"] or not an:
            return .85 + .15 * (.5 * rb + .5 * tb)
        b = lambda bs, v: bs[min(2, math.floor(v * 3))]["f"]
        return (1 - learn["strength"] * (1 - b(learn["rain"], an["rain"]))) * (1 - learn["strength"] * (1 - b(learn["temp"], an["temp"])))

    def bets(self, date):
        day = doy(date)
        out = []
        learn = self.wx_learn()
        all_trips = [f for f in self.finds if f.get("locationId") != OTHER_LOC]
        p0c = {}

        def p0(sid):
            if sid not in p0c:
                p0c[sid] = sum(1 for f in all_trips if self.has_species(f, sid)) / max(1, len(all_trips))
            return p0c[sid]
        for L in self.live_locs:
            if not has_coords(L):
                continue
            ft = self.features(L["id"], date)
            an = self.anomaly(L["id"], date) if learn["on"] else None
            trips = [f for f in self.finds if f.get("locationId") == L["id"]]
            for sid, pr in self.profiles(L["id"]).items():
                if pr["n"] < 3:
                    continue
                ss = season_score(day, pr)
                if ss < .05:
                    continue
                rb, rok = band_score(ft and ft["rain"], pr["rain"])
                tb, tok = band_score(ft and ft["temp"], pr["temp"])
                hits = sum(1 for f in trips if self.has_species(f, sid))
                rate = (hits + RATE_PRIOR * p0(sid)) / (len(trips) + RATE_PRIOR)
                score = ss * self.wx_factor(learn, an, rb, tb) * (.35 + .65 * min(1, rate * 1.6))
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
    lang = getattr(m, "lang", "en")
    L_ = lambda key, **v: tr(lang, key, **v)
    name = lambda sid: disp_name(m.sp_by_id.get(sid), lang)
    color = lambda sid: (m.sp_by_id.get(sid) or {}).get("color") or "#888888"
    lname = lambda lid: disp_name(m.locs.get(lid), lang)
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
        out.append({"color": color(top), "title": L_("Most collected: {species}", species=name(top)),
                    "sub": L_("{l} L in {n} trips · {y} seasons", l=math.floor(sp[top]['l'] + .5), n=sp[top]['n'], y=len(sp[top]['y']))})
    if loc:
        top = sorted(loc, key=lambda k: (-loc[k], k))[0]
        out.append({"color": "#7cc46b", "title": L_("Most visited: {place}", place=lname(top)),
                    "sub": L_("{n} trips · finds on {pct}% of them", n=loc[top], pct=math.floor(100 * hit.get(top, 0) / loc[top] + .5))})
    if yr:
        top = sorted(yr, key=lambda k: (-yr[k]["l"], k))[0]
        if yr[top]["l"] > 0:
            out.append({"color": "#e8a33d", "title": L_("Best season: {year}", year=top), "sub": L_("{l} L in {n} trips", l=math.floor(yr[top]['l'] + .5), n=yr[top]['n'])})
    if big:
        f, tot, t = big
        main = sorted(t, key=lambda k: (-t[k], k))[0]
        out.append({"color": color(main), "title": L_("Biggest haul: {l} L", l=r1s(tot)),
                    "sub": L_("{date} · {place} · mostly {species}", date=fmt_date(f['date']), place=lname(f.get('locationId')), species=name(main))})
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
        out.append({"color": s.get("color") or "#888888", "title": f"🏆 {disp_name(s, getattr(m, 'lang', 'en'))} {fmt_g(r.get('grams', 0))} g", "sub": sub})
    return out


def build_slides(m, next_up, prof):
    slides = []
    if next_up:
        lang = getattr(m, "lang", "en")
        slides.append({"color": next_up["color"], "title": tr(lang, "Next up: {species}", species=next_up['species']),
                       "sub": tr(lang, "from about {from} · in {n} days", **{"from": next_up['from'], "n": next_up['inDays']})})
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


_FI_NUM = re.compile(r"(?<![\d.,])(-?\d+)\.(\d)(?![\d.])")


def local_nums(x, lang):
    """Finnish: decimal comma for numbers with one decimal (4.9 -> 4,9); dates, colours and versions untouched. Mirrors localNums()."""
    if lang != "fi":
        return x
    if isinstance(x, str):
        if re.match(r"^\d{4}-\d\d-\d\d$|^#", x) or re.search(r"ersio|ersion|Sieniloki \d|Forage Log \d", x):
            return x
        return _FI_NUM.sub(r"\1,\2", x)
    if isinstance(x, list):
        return [local_nums(v, lang) for v in x]
    if isinstance(x, dict):
        return {k: (v if k in ("color", "date", "updated", "weather") else local_nums(v, lang)) for k, v in x.items()}
    return x


def widget_summary(records, weather, n_bets=3, n_places=3, lang="en"):
    return local_nums(_widget_summary(records, weather, n_bets, n_places, lang), lang)


def _widget_summary(records, weather, n_bets=3, n_places=3, lang="en"):
    m = Model(records, weather)
    m.lang = lang
    today = dt.date.today().isoformat()
    bets = []
    for b in m.bets(today)[:n_bets]:
        s, pr = m.sp_by_id.get(b["sid"], {}), b["pr"]
        L_ = lambda key, **v: tr(lang, key, **v)
        why = [L_("season {from}–{to}", **{"from": doy_label(pr['season']['p10']), "to": doy_label(pr['season']['p90'])})]
        if b["ft"] and pr["rain"] and pr["rain"]["n"] >= 3:
            why.append(L_("rain {mm} mm", mm=jround(b['ft']['rain'])) + " " + L_("(usual {a}–{b})", a=jround(pr['rain']['p25']), b=jround(pr['rain']['p75'])))
        if b["ft"] and pr["temp"] and pr["temp"]["n"] >= 3:
            why.append(f"{b['ft']['temp']:.1f} °C " + L_("(usual {a}–{b})", a=f"{pr['temp']['p25']:.1f}", b=f"{pr['temp']['p75']:.1f}"))
        why.append(L_("found here {hits}/{trips} trips", hits=b['hits'], trips=b['trips']) if b["trips"] else L_("no trips here yet"))
        mark = lambda ok: "✓" if ok is True else "~" if ok == "near" else "✗" if ok is False else ""
        short = []
        if b["ft"]:
            short += [f"{L_('rain {mm} mm', mm=jround(b['ft']['rain']))} {mark(b['rok'])}".strip(), f"{b['ft']['temp']:.1f} °C {mark(b['tok'])}".strip()]
        short.append(L_("found {hits}/{trips}", hits=b['hits'], trips=b['trips']) if b["trips"] else L_("new place"))
        bets.append({"species": disp_name(s, lang), "color": s.get("color") or "#888888", "place": disp_name(b["loc"], lang),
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
        places.append({"name": disp_name(L, lang), "trips": trips.get(L["id"], 0),
                       "rain14": None if not ft else jround(ft["rain"]),
                       "temp7": None if not ft else jround(ft["temp"] * 10) / 10,
                       "rainNext7": None if fr is None else jround(fr)})

    # nothing in season: say what comes next (around the home place / most visited place nearby)
    around = m.home_area()["around"]
    next_up = None
    if not bets and around:
        P, day = m.profiles(around["id"]), doy(today)
        ups = sorted(((((pr["season"]["p10"] - day) % 366), sid, pr["season"]["p10"]) for sid, pr in P.items() if pr["n"] >= 3),
                     key=lambda x: (x[0], x[1]))
        best = ups[0] if ups else None
        if best:
            s = m.sp_by_id.get(best[1], {})
            next_up = {"species": disp_name(s, lang), "color": s.get("color") or "#888888", "from": doy_label(best[2]),
                       "inDays": math.floor(best[0] + .5)}

    # "what your log says" around the most-visited place (the phone widget cycles through these off-season)
    prof = []
    if around:
        P = m.profiles(around["id"])
        for sid, pr in sorted(((k, v) for k, v in P.items() if v["near"]), key=lambda kv: kv[1]["season"]["p50"])[:12]:
            s = m.sp_by_id.get(sid, {})
            prof.append({"species": disp_name(s, lang), "color": s.get("color") or "#888888",
                         "season": f"{doy_label(pr['season']['p10'])}–{doy_label(pr['season']['p90'])}",
                         "rain": f"{jround(pr['rain']['p25'])}–{jround(pr['rain']['p75'])} mm" if pr["rain"] and pr["rain"]["n"] >= 3 else "",
                         "temp": f"{pr['temp']['p25']:.1f}–{pr['temp']['p75']:.1f} °C" if pr["temp"] and pr["temp"]["n"] >= 3 else "",
                         "n": pr["near"]})

    return {"date": today, "updated": time.strftime("%d.%m.%Y %H:%M"), "bets": bets, "places": places,
            "nextUp": next_up, "profiles": prof, "slides": [] if bets else build_slides(m, next_up, prof),
            "around": disp_name(around, lang) if around else "",
            "weather": weather.status, "source": "server"}
