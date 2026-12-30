"""Budget & Boosts (SIMULATION) - builds boosts.json for the dashboard's Budget & Boosts tab.

Marketing 2026-12-29: before the system is allowed to spend anything on Meta, it simulates what it would do:
  - which upcoming posts it would boost, with what goal, daily budget, length, audience and interests
  - the used ($4,000/mo) and new ($3,000/mo) budgets paced over the AmEx statement cycle
  - which ads already running should be stopped (car sold, price changed, wrong location)
  - a ledger with a receipt line per boost, to reconcile with the AmEx statement
Nothing here talks to Meta's write API. Live ad numbers come from a read-only pull (tools/boosts/live_ads.json).

  python tools/make_boosts.py --inventory <latest.json> [--today YYYY-MM-DD]
"""
import argparse, datetime as dt, json, re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

CONFIG = {
    "phase": "simulation",                       # simulation -> recommend -> draft -> auto (Kaden decides when)
    "budget": {"used": 4000, "new": 3000},       # monthly, at full setup
    "amex_close_day": 1,                         # statement closes on this day; TODO confirm (early in the month)
    "ad_account": "Kalidy Kia (act_1756628482698408)",
    "card": "AmEx (Facebook spend)",
    "geo": [
        {"name": "Edmond / OKC metro", "center": "Kalidy Kia, 14205 Broadway Extension, Edmond OK", "radius_mi": 50, "point": {"latitude": 35.6539, "longitude": -97.4789},
         "why": "One 50-mile circle covers OKC, Norman, Moore, Yukon, Mustang, Guthrie and Shawnee."},
        {"name": "Stillwater", "center": "Stillwater, OK", "radius_mi": 25, "point": {"latitude": 36.1156, "longitude": -97.0584}, "why": "Tested before; about 60 miles out, no Kia store closer."},
    ],
    "geo_excluded": "Tulsa (about 100 miles, has its own Kia dealers) until boost results say otherwise. Never the whole US.",
    "location_types": "People living in or recently in these areas",
    "age": {"default": [25, 65], "budget_cars": [21, 65], "luxury": [30, 65]},
    "income": "Household income: top 50% of ZIP codes at most - never top 10% only (keeps the audience from getting too small and too narrow).",
    "placements": "Facebook + Instagram feeds, Stories and Reels. Leave out Audience Network and WhatsApp.",
    "per_boost": {"min_daily": 5, "max_daily": 25, "days": 7},
    "weights": {"single_price": 1.3, "single_payment": 1.15, "group_price": 1.0, "group_payment": 0.9},
}

# How the page scores posts (0-100). Priors are industry numbers; each is blended with our own boost
# results as they come in, so the plan shifts toward what actually works here.
SCORING = {
    "parts": {"conversion": 40, "organic": 30, "paid": 20, "fresh": 10},
    "format": {"single_price": 1.0, "single_payment": 0.85, "lease": 0.8, "group_price": 0.75, "group_payment": 0.65},
    "price_over_30k": 0.9,
    "organic_no_data": 15,
    "fresh_days": 14,
    "holiday_after": "2026-12-26", "holiday_factor": 0.5,
    "prior_cost": {"link_click": 0.90, "lead": 39.0},     # $ per result before we have our own
    "prior_weight": {"link_click": 30, "lead": 5},         # how many of our own results it takes to outweigh the prior
    "cutoff": 35,
    "defaults": {"used": 4000, "new": 3000, "flight_days": 7, "reserve_pct": 10, "min_daily": 5, "max_daily": 40, "max_boosts": 6, "pace_cap": 1.5},
    "triggers": {"cpr_multiple": 3, "cpr_after_spend": 25},
}


def learn(ads):
    """Our own in-area results by result type (link clicks for single cars, leads for groups). Ads shown to the whole US are left out."""
    out = {"link_click": {"spend": 0.0, "results": 0, "ads": 0}, "lead": {"spend": 0.0, "results": 0, "ads": 0}}
    for a in ads:
        if (a.get("targeting") or {}).get("location") == "Entire United States": continue
        lab = (a.get("result_label") or "").lower()
        k = "lead" if "lead" in lab else "link_click" if "click" in lab else None
        if not k or not a.get("spend"): continue
        out[k]["spend"] += a["spend"]; out[k]["results"] += a.get("results") or 0; out[k]["ads"] += 1
    for v in out.values(): v["spend"] = round(v["spend"], 2)
    return out


ESTIMATES, POSTS_BY_ID = {}, {}


def money(x): return f"${x:,.0f}"


def cycle_for(day, close):
    """AmEx statement cycle containing `day`: from the close day of one month to the day before it next month."""
    start = day.replace(day=min(close, 28))
    if day < start:
        start = (start.replace(day=1) - dt.timedelta(days=1)).replace(day=min(close, 28))
    nxt = (start.replace(day=28) + dt.timedelta(days=5)).replace(day=min(close, 28))
    return start, nxt - dt.timedelta(days=1)


def classify(v):
    t = " ".join(str(v.get(k) or "") for k in ("make", "model", "trim")).lower()
    body = (v.get("body") or "").lower()
    price = v.get("price") or 0
    lux = any(m in t for m in ("bmw", "lincoln", "cadillac", "escalade", "lexus", "mercedes", "audi", "genesis", "infiniti", "acura", "land rover", "porsche", "navigator"))
    truck = body == "truck" or any(m in t for m in ("f-150", "silverado", "sierra", "ram 1500", "1500", "tacoma", "tundra", "canyon", "colorado", "ranger", "frontier", "gladiator"))
    offroad = any(m in t for m in ("bronco", "wrangler", "4x4", "trd", "rebel", "zr2", "at4", "trailhawk", "raptor", "x-pro", "wildtrak"))
    three_row = any(m in t for m in ("telluride", "carnival", "sorento", "tahoe", "suburban", "traverse", "explorer", "highlander", "pilot", "expedition", "durango", "acadia", "palisade", "yukon", "navigator", "escalade"))
    return {"luxury": lux, "truck": truck, "offroad": offroad, "family": three_row, "budget": price and price < 20000, "kia": "kia" in t}


# Meta's own interest options, looked up read-only with the Targeting Search API (tools/boosts/interests_lookup.json).
# Picking rules (2026-12-29 research): build each audience from the cars in the post -
#   1. what the car is (make, model, body: "Ford F-Series", "SUVs"),
#   2. what it's used for (towing/hunting for trucks, off-roading/camping for 4x4s, parenting for 3-rows),
#   3. who shops for it (car shopping sites, "Used car", competing models),
# then keep 4-10 that exist in Meta, and check the size of the whole audience inside the radius.
PICKS = {
    "truck":   ["Pickup truck", "Ford F-Series", "Ram Trucks", "Chevrolet Silverado", "Hunting", "Fishing"],
    "offroad": ["Off-roading", "Overlanding", "Camping", "Jeep Wrangler", "Ford Bronco"],
    "family":  ["SUVs", "Parenting"],
    "van":     ["Minivans", "Parenting"],
    "luxury":  ["Luxury vehicle", "Cadillac", "Lincoln Motor Company", "BMW", "Cadillac Escalade"],
    "budget":  ["Used car", "Commuting"],
    "kia":     ["Kia Motors", "Kia Sportage", "Hyundai"],
    "shopping": ["Cars.com", "AutoTrader.com", "Kelley Blue Book", "Carfax (company)", "Car dealership"],
    "new":     ["Vehicle leasing", "Car finance"],
}
MAKE_INTEREST = {"toyota": "Toyota", "ford": "Ford Motor Company", "chevrolet": "Chevrolet", "gmc": "GMC (automobile)", "jeep": "Jeep",
                 "subaru": "Subaru", "cadillac": "Cadillac", "bmw": "BMW", "lincoln": "Lincoln Motor Company", "kia": "Kia Motors",
                 "dodge": "Dodge", "ram": "Ram Trucks", "hyundai": "Hyundai"}
MODEL_INTEREST = {"tacoma": "Toyota Tacoma", "bronco": "Ford Bronco", "wrangler": "Jeep Wrangler", "tahoe": "Chevrolet Tahoe",
                  "escalade": "Cadillac Escalade", "sportage": "Kia Sportage", "forester": "Subaru Forester", "silverado": "Chevrolet Silverado",
                  "f-150": "Ford F-Series", "1500": "Ram Trucks"}


def _lib():
    try:
        rows = json.loads((HERE / "boosts" / "interests_lookup.json").read_text(encoding="utf-8"))
    except Exception:
        rows = []
    return {r["name"]: r for r in rows}


LIB = _lib()


def interests(vs, kind):
    """Detailed targeting from the cars in the post, using only interests Meta says exist (with their ids and US sizes)."""
    tags = [classify(v) for v in vs]
    names = []
    for v in vs:   # the exact models first, then the makes
        t = " ".join(str(v.get(k) or "") for k in ("model", "trim")).lower()
        for key, nm in MODEL_INTEREST.items():
            if key in t: names.append(nm)
    for v in vs:
        nm = MAKE_INTEREST.get((v.get("make") or "").lower())
        if nm: names.append(nm)
    names = names[:4]   # at most 4 make/model interests
    if any((v.get("body") or "").lower() == "van" or "carnival" in str(v.get("model") or "").lower() for v in vs): names += PICKS["van"]
    for k in ("truck", "offroad", "family", "luxury", "budget", "kia"):
        if any(t[k] for t in tags): names += PICKS[k][:3]   # 3 use-case interests per kind of car
    names += PICKS["shopping"][:3]
    if kind == "new": names += PICKS["new"]
    out, seen = [], set()
    for nm in names:
        r = LIB.get(nm)
        if r and r["id"] not in seen:
            seen.add(r["id"]); out.append({"id": r["id"], "name": r["name"], "us_size": r.get("size_low")})
    return out[:12]


def audience_name(vs, kind, single):
    t = [classify(v) for v in vs]
    seg = ("Trucks" if any(x["truck"] for x in t) else "Luxury" if any(x["luxury"] for x in t) else
           "Family SUVs" if any(x["family"] for x in t) else "Off-road" if any(x["offroad"] for x in t) else
           "Budget" if all(x["budget"] for x in t) else "Kia" if all(x["kia"] for x in t) else "Mixed")
    ps = [v.get("price") or 0 for v in vs]
    band = ((f"${min(ps)//1000}k-${(max(ps)+999)//1000}k" if len(vs) > 1 else f"~${round(ps[0] / 1000)}k")
            if ps and max(ps) else "")
    return f"OKC 50mi + Stillwater · {kind.title()} {seg} {band}".strip()


def ages(vs):
    t = [classify(v) for v in vs]
    if all(x["budget"] for x in t): return CONFIG["age"]["budget_cars"]
    if any(x["luxury"] for x in t): return CONFIG["age"]["luxury"]
    return CONFIG["age"]["default"]


def check_cars(vs, inv):
    """Every car still for sale at the same price?"""
    out = []
    for v in vs:
        cur = inv.get(v.get("stock_number"))
        name = f"{v.get('year')} {v.get('make')} {v.get('model')} ({v.get('stock_number')})"
        if not cur or cur.get("availability") != "available":
            out.append({"stock": v.get("stock_number"), "issue": "sold", "text": f"{name} is no longer on the website"})
        elif v.get("price") and cur.get("price") and int(cur["price"]) != int(v["price"]):
            out.append({"stock": v.get("stock_number"), "issue": "price", "text": f"{name}: post says {money(v['price'])}, website now {money(cur['price'])}"})
    return out


LINE = re.compile(r"(\d{4})\s+([A-Za-z\-]+)\s+(.+?)\s+[–-]\s+\$([\d,]+)")


def check_caption(lines, inv_list):
    """For live ads made outside the system: match each '2021 Ford Escape SE – $14,500' line to the website."""
    out = []
    for ln in lines:
        m = LINE.search(ln)
        if not m: continue
        y, mk, rest, pr = int(m.group(1)), m.group(2), m.group(3), int(m.group(4).replace(",", ""))
        rest = re.sub(r"\(.*?\)", "", rest).strip()
        model = rest.split()[0]
        cands = [v for v in inv_list if v["year"] == y and (v["make"] or "").lower() == mk.lower() and (v["model"] or "").lower().startswith(model.lower()[:4])]
        trim_words = [w.lower() for w in rest.split()[1:] if w.lower() not in ("4x4", "awd", "4wd")]
        def has(word, v):
            hay = (str(v.get("trim") or "") + " " + str(v.get("model") or "")).lower()
            return re.search(r"(^|[\s-])" + re.escape(word) + r"($|[\s-])", hay) is not None
        best = [v for v in cands if all(has(w, v) for w in trim_words)]
        name = f"{y} {mk} {rest}"
        if not best:
            out.append({"issue": "sold", "text": f"{name} is no longer on the website"})
        elif not any(int(v["price"] or 0) == pr for v in best):
            now = ", ".join(money(v["price"]) for v in best[:2])
            out.append({"issue": "price", "text": f"{name}: ad says {money(pr)}, website now {now}"})
    return out


def lead_form(post_title, vs, kind):
    n = len(vs)
    head = f"{post_title}: get prices and availability"[:60]
    desc = (f"Tell us which of these {n} vehicles you'd like to see. Kalidy Kia in Edmond will text or call with the "
            f"price, availability and a test drive time. No obligation.")
    return {"headline": head, "description": desc,
            "questions": ["Full name", "Phone number", "Email", "Which vehicle? (multiple choice: one per car in the post)", "When would you like to come in? (this week / next week / just looking)"],
            "thank_you": "Thanks! A Kalidy Kia team member will reach out shortly. Call 405-233-9202 any time.",
            "privacy": "https://kalidykia.com/privacy-policy",
            "leads_to": "TO DECIDE: CRM / DriveAuto (ask Allan) - right now nobody knows where the existing form's leads go"}


def from_caption(p, inv_list):
    """Older posts made before specs were saved: find the cars from stock numbers or 'YEAR MAKE MODEL - $PRICE' lines in the caption, else the title."""
    cap = p.get("caption") or (p["versions"][-1].get("caption") if p.get("versions") else "") or ""
    if isinstance(cap, dict): cap = " ".join(str(x) for x in cap.values())
    found = []
    stocks = {v["stock_number"]: v for v in inv_list}
    for st in re.findall(r"\b([A-Z]{1,3}\d{3,6}[A-Z]?)\b", cap):
        if st in stocks and stocks[st] not in found: found.append(stocks[st])
    if not found:
        for y, mk, rest, pr in LINE.findall(cap):
            for v in inv_list:
                if str(v["year"]) == y and v["make"].lower() == mk.lower() and rest.lower().startswith(v["model"].lower()) and v not in found:
                    found.append(v); break
    if not found and p.get("type") == 2:
        t = (p.get("title") or "")
        mm = re.match(r"(\d{4})\s+(\S+)\s+(.+)", t)
        if mm:
            for v in inv_list:
                if str(v["year"]) == mm[1] and v["make"].lower() == mm[2].lower() and mm[3].lower().startswith(v["model"].lower()):
                    found.append(v); break
    vs = [{"stock_number": v["stock_number"], "year": v["year"], "make": v["make"], "model": v["model"], "trim": v.get("trim"),
           "price": v.get("price"), "mileage": v.get("mileage"), "url": v.get("url"), "condition": v.get("condition")} for v in found]
    pm = "monthly" if re.search(r"/mo\b", cap) else "price"
    return {"vehicles": vs, "price_mode": pm, "from_caption": True,
            "missing": None if vs else (f"{p.get('title')} isn't on the website any more" if p.get("type") == 2 else "None of this post's cars are on the website any more")}


def build(today, inv_doc):
    global ESTIMATES, POSTS_BY_ID
    posts = json.loads((REPO / "posts.json").read_text(encoding="utf-8"))["posts"]
    POSTS_BY_ID = {p["id"]: p for p in posts}
    try: ESTIMATES = json.loads((HERE / "boosts" / "estimates.json").read_text(encoding="utf-8"))
    except Exception: ESTIMATES = {}
    inv_list = inv_doc["vehicles"]
    inv = {v["stock_number"]: v for v in inv_list}
    meta_dir = HERE / "boosts" / "meta"
    live = json.loads((HERE / "boosts" / "live_ads.json").read_text(encoding="utf-8"))
    cs, ce = cycle_for(today, CONFIG["amex_close_day"])
    days_left = (ce - today).days + 1
    cycle_days = (ce - cs).days + 1

    # ---- candidates: real vehicle posts from 14 days back through the next 7 days ----
    # (posts already out can still be boosted; the page scores them with live analytics)
    running = {}
    for a in live["ads"]:
        if a.get("post_id") and a.get("status") != "paused": running.setdefault(a["post_id"], []).append(a["id"])
    cands = []
    for p in posts:
        if not p.get("real") or p.get("type") not in (1, 2, 5): continue
        if not ((today - dt.timedelta(days=14)).isoformat() <= p["date"] <= (today + dt.timedelta(days=7)).isoformat()): continue
        m = None
        for ver in reversed(p["versions"]):           # newest version that has a spec
            mf = meta_dir / f"{ver['folder']}.json"
            if mf.exists(): m = json.loads(mf.read_text(encoding="utf-8")); break
        if m is None: m = from_caption(p, inv_list)
        vs = []
        for v in m["vehicles"]:
            cur = inv.get(v["stock_number"]) or {}
            vs.append(dict(v, body=cur.get("body"), condition=cur.get("condition") or v.get("condition")))
        kind = "new" if (vs and all((v.get("condition") or "") == "new" for v in vs)) or (not vs and p["type"] == 5) else "used"
        single = len(vs) == 1 or (not vs and p["type"] in (2, 5))
        pm = m.get("price_mode") or "price"
        payment = pm in ("monthly", "lease")
        issues = check_cars(vs, inv) if vs else [{"issue": "sold", "text": m.get("missing") or "The cars in this post aren't on the website any more"}]
        holiday = m.get("motif") in ("christmas",) or "holiday" in (p.get("title") or "").lower()
        w = CONFIG["weights"][("single_" if single else "group_") + ("payment" if payment else "price")]
        if holiday: w *= 0.5
        prices = [v.get("price") for v in vs if v.get("price")]
        cands.append({"post_id": p["id"], "code": p.get("code"), "title": p.get("title") or p.get("theme"), "date": p["date"], "time": p.get("time"),
                      "type": p["type"], "kind": kind, "single": single, "price_mode": pm, "payment": payment, "weight": w,
                      "holiday": holiday, "min_price": min(prices) if prices else None, "running": running.get(p["id"], []),
                      "sold": any(i["issue"] == "sold" for i in issues), "price_changed": any(i["issue"] == "price" for i in issues),
                      "vehicles": vs, "issues": issues, "lease": m.get("lease"), "from_caption": m.get("from_caption", False)})

    # ---- pace each budget: what's left of the cycle, spread over the days left, then this week's share ----
    actual = {"used": 0.0, "new": 0.0}
    for a in live["ads"]:
        actual[a.get("condition", "used")] += a.get("spend") or 0
    plan_rows = []
    pb = CONFIG["per_boost"]
    for kind in ("used", "new"):
        left = max(0.0, CONFIG["budget"][kind] - actual[kind])
        week_cap = CONFIG["budget"][kind] / cycle_days * 7   # steady pace: the monthly budget spread evenly over the cycle
        ok = [c for c in cands if c["kind"] == kind and not any(i["issue"] == "sold" for i in c["issues"])]
        tw = sum(c["weight"] for c in ok) or 1
        for c in cands:
            if c["kind"] != kind: continue
            if any(i["issue"] == "sold" for i in c["issues"]):
                c.update(boost=False, why="Don't boost: " + "; ".join(i["text"] for i in c["issues"] if i["issue"] == "sold") + ". Remake the post without it first.")
                plan_rows.append(c); continue
            if c["issues"]:
                c["why"] = ("Boost the remade version: " + "; ".join(i["text"] for i in c["issues"])
                            + ". The post check remakes it with the new price before it goes out.")
            daily = max(pb["min_daily"], min(pb["max_daily"], round(week_cap * c["weight"] / tw / pb["days"])))
            c.update(boost=True, daily=daily, days=pb["days"], total=daily * pb["days"])
            plan_rows.append(c)
        alloc = sum(c.get("total", 0) for c in plan_rows if c["kind"] == kind and c.get("boost"))
        CONFIG.setdefault("_pace", {})[kind] = {"budget": CONFIG["budget"][kind], "actual": round(actual[kind], 2), "left": round(left, 2),
                                                "week_cap": round(week_cap, 2), "planned_week": alloc, "boosts": sum(1 for c in plan_rows if c["kind"] == kind and c.get("boost")),
                                                "unused_week": round(max(0, week_cap - alloc), 2)}

    # ---- the boost spec for each post ----
    for c in plan_rows:
        vs = c["vehicles"]
        if c["single"]:
            goal = {"objective": "Traffic", "optimize": "Landing page views", "button": "Shop now",
                    "url": vs[0].get("url") if vs else None, "why": "Single car: send people straight to its listing."}
            if not vs: goal["why"] = "The car in this post sold, so there is no listing to send people to."
        else:
            goal = {"objective": "Leads", "optimize": "Leads (instant form)", "button": "Get offer",
                    "lead_form": lead_form(c["title"], vs, c["kind"]), "why": "Group post: an instant form asks which car they want."}
        tag = f"utm_source=facebook&utm_medium=paid_social&utm_campaign={(c['code'] or c['post_id']).lower()}&utm_content={{{{ad.id}}}}&utm_term={{{{placement}}}}"
        goal["url_parameters"] = tag
        if goal.get("url"): goal["tracked_url"] = goal["url"] + ("&" if "?" in goal["url"] else "?") + tag
        goal["form_type"] = "Higher intent (adds a review screen before sending)" if not c["single"] else None
        c["goal"] = goal
        sac = "Financial products and services" if c["payment"] else "None"
        aud = {"name": audience_name(vs, c["kind"], c["single"]), "geo": CONFIG["geo"], "location_types": CONFIG["location_types"],
               "special_ad_category": sac}
        if c["payment"]:
            aud.update(ages="18-65+ (set by Meta)", interests=[], income="Not allowed",
                       note="This post shows monthly payments or a lease, so Meta requires the Financial products and services category: no age, gender, ZIP or most detailed targeting, radius at least 15 miles, and the lead form can't ask age or location. Boost a price-only version instead if you want full targeting.")
        else:
            a = ages(vs)
            aud.update(ages=f"{a[0]}-{a[1]}+" if a[1] >= 65 else f"{a[0]}-{a[1]}", interests=interests(vs, c["kind"]), income=CONFIG["income"],
                       note="Advantage+ audience OFF (it widened the Forester ad to the whole US).")
        c["audience"] = aud
        geo = {"custom_locations": [dict(g["point"], radius=g["radius_mi"], distance_unit="mile") for g in CONFIG["geo"]],
               "location_types": ["home", "recent"]}
        spec = {"geo_locations": geo, "publisher_platforms": ["facebook", "instagram"]}
        if not c["payment"]:
            a2 = ages(vs); spec.update(age_min=a2[0], age_max=a2[1])
            if aud["interests"]: spec["flexible_spec"] = [{"interests": [{"id": i["id"], "name": i["name"]} for i in aud["interests"]]}]
        c["targeting_spec"] = spec
        est = ESTIMATES.get(c["code"] or c["post_id"]) or {}
        if est:
            lo, hi = est.get("lower"), est.get("upper")
            area = (ESTIMATES.get("_area") or {}).get("upper") or 0
            share = round(100 * hi / area) if area and hi else None
            size_note = ("Too small: add interests or widen the radius" if hi is not None and 0 <= hi < 20000 else
                         "The whole area: no age or interest limits (Financial category)" if c["payment"] else
                         f"About {share}% of everyone in the area. Broad interests (Camping, Parenting) do most of that; Meta treats interests as suggestions anyway" if share and share >= 30 else
                         "Good size for a 7-day boost")
            aud["estimate"] = {"lower": lo, "upper": hi, "share_pct": share, "note": size_note, "at": est.get("at")}
        pp = POSTS_BY_ID.get(c["post_id"]) or {}
        c["thumb"] = (pp.get("slides") or [None])[0]
        c["placements"] = CONFIG["placements"]
        c["stop_rules"] = ["Stop the day any car in it sells or changes price (checked every 30 minutes with the post check)",
                           "Stop after 7 days, or sooner if cost per result is over 3x the account average after $25 spent",
                           "Never run outside the target area"]
        c["urls"] = [{"label": f"{v['year']} {v['make']} {v['model']} {v.get('trim') or ''}".strip(), "stock": v["stock_number"], "url": v.get("url"), "price": v.get("price")} for v in vs]
        c["copy_note"] = "Ad text = the post caption; for the boost, add the listing link on its own line" + (": " + ((vs[0].get("url") if vs else "") or "") if c["single"] else " for each car in the lead form's thank-you screen")

    # ---- ads already running: what to stop ----
    alerts, live_rows = [], []
    for a in live["ads"]:
        iss = []
        if a.get("stocks"): iss += check_cars([{"stock_number": s, "year": "", "make": "", "model": a["title"], "price": None} for s in a["stocks"]], inv)
        iss += check_caption(a.get("caption_list") or [], inv_list)
        if a.get("title", "").startswith("New Leads") and not any(v["make"] == "Subaru" and v["model"] == "Forester" and v["year"] == 2020 for v in inv_list):
            iss.append({"issue": "sold", "text": "No 2020 Subaru Forester on the website any more"})
        tg = a.get("targeting") or {}
        if tg.get("location") == "Entire United States":
            iss.insert(0, {"issue": "geo", "text": "Shown to the whole United States: only $1.42 of the spend and 1 of 52 leads were in Oklahoma"})
        sold = sum(1 for i in iss if i["issue"] == "sold")
        if a.get("status") == "paused": iss = []   # already stopped
        act = "Paused" if a.get("status") == "paused" else ("Stop now" if any(i["issue"] == "geo" for i in iss) or sold and a.get("single", len(a.get("caption_list") or []) <= 1)
               else "Stop or edit" if sold else "Edit prices" if iss else "OK")
        lp = POSTS_BY_ID.get(a.get("post_id")) or {}
        live_rows.append(dict(a, thumb=(lp.get("slides") or [None])[0], post_code=lp.get("code"), issues=iss, action=act, cpr=round(a["spend"] / a["results"], 2) if a.get("results") else None))
        if act not in ("OK", "Paused"): alerts.append({"ad": a["title"], "action": act, "issues": [i["text"] for i in iss], "who": a.get("created_by")})

    # ---- ledger: one receipt line per boost in this AmEx cycle (actual so far + simulated plan) ----
    ledger = []
    for a in live_rows:
        ledger.append({"ref": "ACT-" + a["id"], "status": "actual", "date": a["start"], "what": a["title"], "account": a["account"],
                       "created_by": a.get("created_by"), "budget": a.get("condition", "used"), "amount": a["spend"],
                       "note": "Spend so far (read " + live["read_at"][:16].replace("T", " ") + ")"})
    for c in []:   # simulated lines are now worked out on the page from the budget entered there
        if c.get("boost"):
            ledger.append({"ref": "SIM-" + (c["code"] or c["post_id"]), "status": "simulated", "date": c["date"], "what": c["title"],
                           "account": CONFIG["ad_account"], "created_by": "System (simulation)", "budget": c["kind"], "amount": c["total"],
                           "note": f"{money(c['daily'])}/day x {c['days']} days, {c['goal']['objective']}"})

    return {"generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "today": today.isoformat(),
            "inventory_at": inv_doc.get("retrieved_at"), "phase": CONFIG["phase"],
            "cycle": {"start": cs.isoformat(), "end": ce.isoformat(), "days": cycle_days, "days_left": days_left, "close_day": CONFIG["amex_close_day"], "close_day_confirmed": False},
            "config": {k: v for k, v in CONFIG.items() if not k.startswith("_")}, "pace": CONFIG["_pace"],
            "alerts": alerts, "live": live_rows, "other_active_ads": live.get("other_active_ads"), "live_read_at": live["read_at"],
            "plan": plan_rows, "ledger": ledger, "scoring": SCORING, "learn": learn(live["ads"]),
            "todo": [
                {"item": "Confirm with management: pause a GROUP boost when 2+ of its cars sell (current setting), or at 1, or never (just flag)?", "who": "Kaden + GM"},
                {"item": "Confirm with management: should a price change pause a boost (price up only / any change) or only be flagged (current setting)?", "who": "Kaden + GM"},
                {"item": "Make a Meta System User key (ads_read, ads_management, pages_manage_ads, pages_read_engagement, pages_show_list, leads_retrieval; Kalidy Kia ad account + Page with Create ads and Leads access) and run install_stopper.ps1 on vid1.", "who": "Kaden"},
                {"item": "Manager sign-in on the dashboard, so the Boost and Pause buttons can go live (button press -> private queue -> vid1 does it with the key).", "who": "Claude, after the key"},
                {"item": "Run this planner on vid1 after each data pull, so sold cars and new posts drop in and out on their own (today it's run by hand).", "who": "Claude"},
                {"item": "After a few days of dry runs look right: set Configuration/boost_stopper.json mode to \"live\".", "who": "Kaden"},
                {"item": "Get access to the ad account Corey's boosts run from (Business Suite > Ads shows 'Created by Corey Suter' but not the account).", "who": "Corey / Kaden"},
                {"item": "Ask Allan (DriveAuto) which ad account runs the 'Why shop anywhere else?', K4 and Lincoln ads, and to share it read-only.", "who": "Kaden"},
                {"item": "Find where lead form leads go (Meta Leads Center) and pick the destination (CRM / DriveAuto / email).", "who": "Kaden"},
                {"item": "Confirm the card statement closing day (set to the 1st for now).", "who": "Kaden"},
                {"item": "Reconnect the Facebook connection with leads access so the system can read lead forms.", "who": "Kaden + Claude"},
                {"item": "Meta Pixel + Conversions API on kalidykia.com, and tracking links on boosted posts, to measure visits and leads per boost.", "who": "Website vendor"},
            ]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--inventory", required=True); ap.add_argument("--today")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    out = build(today, json.loads(Path(a.inventory).read_text(encoding="utf-8")))
    (REPO / "boosts.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(len(out["plan"]), "posts planned,", len(out["alerts"]), "alerts")
