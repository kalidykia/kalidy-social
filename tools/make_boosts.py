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
        {"name": "Edmond / OKC metro", "center": "Kalidy Kia, 14205 Broadway Extension, Edmond OK", "radius_mi": 50,
         "why": "One 50-mile circle covers OKC, Norman, Moore, Yukon, Mustang, Guthrie and Shawnee."},
        {"name": "Stillwater", "center": "Stillwater, OK", "radius_mi": 25, "why": "Tested before; about 60 miles out, no Kia store closer."},
    ],
    "geo_excluded": "Tulsa (about 100 miles, has its own Kia dealers) until boost results say otherwise. Never the whole US.",
    "location_types": "People living in or recently in these areas",
    "age": {"default": [25, 65], "budget_cars": [21, 65], "luxury": [30, 65]},
    "income": "Household income: top 50% of ZIP codes at most - never top 10% only (keeps the audience from getting too small and too narrow).",
    "placements": "Facebook + Instagram feeds, Stories and Reels. Leave out Audience Network and WhatsApp.",
    "per_boost": {"min_daily": 5, "max_daily": 25, "days": 7},
    "weights": {"single_price": 1.3, "single_payment": 1.15, "group_price": 1.0, "group_payment": 0.9},
}

CAR_SITES = ["Autotrader", "Cars.com", "CarGurus", "Edmunds", "Kelley Blue Book", "Carfax"]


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


def interests(vs, kind):
    """Detailed targeting ideas built from the cars in the post (check each one exists in Ads Manager when it goes live)."""
    tags = [classify(v) for v in vs]
    makes = []
    for v in vs:
        mk = v.get("make")
        if mk and mk not in makes: makes.append(mk)
    out = []
    if any(t["truck"] for t in tags): out += ["Pickup trucks", "Towing", "Hunting", "Fishing", "Ford F-Series", "Ram Trucks", "Chevrolet Silverado"]
    if any(t["offroad"] for t in tags): out += ["Off-roading", "Overlanding", "Camping", "Jeep Wrangler", "Ford Bronco"]
    if any(t["family"] for t in tags): out += ["Sport utility vehicles", "Minivans", "Family vacations", "Parents (with kids at home)"]
    if any(t["luxury"] for t in tags): out += ["Luxury vehicles", "Golf", "Fine dining"]
    if any(t["budget"] for t in tags): out += ["Used cars", "First-time car buyers", "Commuting"]
    if any(t["kia"] for t in tags): out += ["Kia Motors", "Kia Telluride", "Kia Sportage", "Hyundai"]
    out += [f"{m} (vehicle make)" for m in makes[:4]]
    out += CAR_SITES
    if kind == "new": out += ["New car shoppers (in-market)", "Leasing"]
    seen, res = set(), []
    for x in out:
        if x not in seen: seen.add(x); res.append(x)
    return res[:16]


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


def build(today, inv_doc):
    posts = json.loads((REPO / "posts.json").read_text(encoding="utf-8"))["posts"]
    inv_list = inv_doc["vehicles"]
    inv = {v["stock_number"]: v for v in inv_list}
    meta_dir = HERE / "boosts" / "meta"
    live = json.loads((HERE / "boosts" / "live_ads.json").read_text(encoding="utf-8"))
    cs, ce = cycle_for(today, CONFIG["amex_close_day"])
    days_left = (ce - today).days + 1
    cycle_days = (ce - cs).days + 1

    # ---- candidates: real vehicle posts from today through the next 7 days ----
    cands = []
    for p in posts:
        if not p.get("real") or p.get("type") not in (1, 2, 5): continue
        if not (today.isoformat() <= p["date"] <= (today + dt.timedelta(days=7)).isoformat()): continue
        folder = p["versions"][-1]["folder"]
        mf = meta_dir / f"{folder}.json"
        if not mf.exists(): continue
        m = json.loads(mf.read_text(encoding="utf-8"))
        vs = []
        for v in m["vehicles"]:
            cur = inv.get(v["stock_number"]) or {}
            vs.append(dict(v, body=cur.get("body"), condition=cur.get("condition") or v.get("condition")))
        kind = "new" if vs and all((v.get("condition") or "") == "new" for v in vs) else "used"
        single = len(vs) == 1
        pm = m.get("price_mode") or "price"
        payment = pm in ("monthly", "lease")
        issues = check_cars(vs, inv)
        holiday = m.get("motif") in ("christmas",)
        w = CONFIG["weights"][("single_" if single else "group_") + ("payment" if payment else "price")]
        if holiday: w *= 0.5
        cands.append({"post_id": p["id"], "code": p.get("code"), "title": p.get("title") or p.get("theme"), "date": p["date"], "time": p.get("time"),
                      "type": p["type"], "kind": kind, "single": single, "price_mode": pm, "payment": payment, "weight": w,
                      "vehicles": vs, "issues": issues, "lease": m.get("lease")})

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
                    "url": vs[0].get("url"), "why": "Single car: send people straight to its listing."}
        else:
            goal = {"objective": "Leads", "optimize": "Leads (instant form)", "button": "Get offer",
                    "lead_form": lead_form(c["title"], vs, c["kind"]), "why": "Group post: an instant form asks which car they want."}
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
        c["placements"] = CONFIG["placements"]
        c["stop_rules"] = ["Stop the day any car in it sells or changes price (checked every 30 minutes with the post check)",
                           "Stop after 7 days, or sooner if cost per result is over 3x the account average after $25 spent",
                           "Never run outside the target area"]
        c["urls"] = [{"label": f"{v['year']} {v['make']} {v['model']} {v.get('trim') or ''}".strip(), "stock": v["stock_number"], "url": v.get("url"), "price": v.get("price")} for v in vs]
        c["copy_note"] = "Ad text = the post caption; for the boost, add the listing link on its own line" + (": " + (vs[0].get("url") or "") if c["single"] else " for each car in the lead form's thank-you screen")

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
        act = ("Stop now" if any(i["issue"] == "geo" for i in iss) or sold and a.get("single", len(a.get("caption_list") or []) <= 1)
               else "Stop or edit" if sold else "Edit prices" if iss else "OK")
        live_rows.append(dict(a, issues=iss, action=act, cpr=round(a["spend"] / a["results"], 2) if a.get("results") else None))
        if act != "OK": alerts.append({"ad": a["title"], "action": act, "issues": [i["text"] for i in iss], "who": a.get("created_by")})

    # ---- ledger: one receipt line per boost in this AmEx cycle (actual so far + simulated plan) ----
    ledger = []
    for a in live_rows:
        ledger.append({"ref": "ACT-" + a["id"], "status": "actual", "date": a["start"], "what": a["title"], "account": a["account"],
                       "created_by": a.get("created_by"), "budget": a.get("condition", "used"), "amount": a["spend"],
                       "note": "Spend so far (read " + live["read_at"][:16].replace("T", " ") + ")"})
    for c in plan_rows:
        if c.get("boost"):
            ledger.append({"ref": "SIM-" + (c["code"] or c["post_id"]), "status": "simulated", "date": c["date"], "what": c["title"],
                           "account": CONFIG["ad_account"], "created_by": "System (simulation)", "budget": c["kind"], "amount": c["total"],
                           "note": f"{money(c['daily'])}/day x {c['days']} days, {c['goal']['objective']}"})

    return {"generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "today": today.isoformat(),
            "inventory_at": inv_doc.get("retrieved_at"), "phase": CONFIG["phase"],
            "cycle": {"start": cs.isoformat(), "end": ce.isoformat(), "days": cycle_days, "days_left": days_left, "close_day": CONFIG["amex_close_day"], "close_day_confirmed": False},
            "config": {k: v for k, v in CONFIG.items() if not k.startswith("_")}, "pace": CONFIG["_pace"],
            "alerts": alerts, "live": live_rows, "other_active_ads": live.get("other_active_ads"), "live_read_at": live["read_at"],
            "plan": plan_rows, "ledger": ledger,
            "todo": [
                {"item": "Get access to the ad account Corey's boosts run from (Business Suite > Ads shows 'Created by Corey Suter' but not the account).", "who": "Corey / Kaden"},
                {"item": "Ask Allan (DriveAuto) which ad account runs the 'Why shop anywhere else?', K4 and Lincoln ads, and to share it read-only.", "who": "Kaden"},
                {"item": "Find where lead form leads go (Meta Leads Center) and pick the destination (CRM / DriveAuto / email).", "who": "Kaden"},
                {"item": "Confirm the AmEx statement closing day (set to the 1st for now).", "who": "Kaden"},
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
