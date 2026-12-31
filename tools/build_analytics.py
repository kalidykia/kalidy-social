# Kalidy Social - builds the dashboard's analytics from Instagram and Google Search Console
# (through Composio) and saves it to the dashboard database. Runs inside the Composio workbench,
# where run_composio_tool is available. Read-only on every platform.
import json, datetime as dt, urllib.request
from zoneinfo import ZoneInfo

SUPA = "https://tselmkzuwacnkrtwvqcp.supabase.co/rest/v1/analytics"
KEY = "sb_publishable_kUTA81-qhHzfMcHTC34Mgg_Bcbz8HV1"   # publishable key, public by design
SITE = "sc-domain:kalidykia.com"
today = dt.datetime.now(ZoneInfo("America/Chicago")).date()
D = lambda n: today - dt.timedelta(days=n)
iso = lambda d: d.isoformat()
errors = []
def ct_day(ts):
    """Meta timestamp (UTC, e.g. 2026-12-23T00:41:12+0000) -> calendar day in Edmond (America/Chicago)."""
    try: return dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").astimezone(ZoneInfo("America/Chicago")).date().isoformat()
    except Exception: return (ts or "")[:10]

def call(slug, args):
    r, e = run_composio_tool(slug, args)
    if e or not r or not r.get("successful", True):
        errors.append(f"{slug}: {e or (r or {}).get('error')}")
        return {}
    d = r.get("data") or {}
    return d.get("data", d) if isinstance(d, dict) and "data" in d and isinstance(d["data"], (dict,)) else d

def ig_series(since, until):
    d = call("INSTAGRAM_GET_USER_INSIGHTS", {"metric": ["reach", "follower_count"], "period": "day", "since": iso(since), "until": iso(until)})
    out = {}
    for m in (d.get("data") or []):
        for v in m.get("values") or []:
            day = (dt.datetime.fromisoformat(v["end_time"].replace("+0000", "+00:00")) - dt.timedelta(days=1)).date().isoformat()
            out.setdefault(day, {"date": day})[{"reach": "reach", "follower_count": "new_followers"}[m["name"]]] = v.get("value")
    return out

def ig_totals(since, until):
    d = call("INSTAGRAM_GET_USER_INSIGHTS", {"metric": ["accounts_engaged", "total_interactions", "views", "profile_views", "website_clicks", "likes", "comments", "shares", "saves"],
             "period": "day", "metric_type": "total_value", "since": iso(since), "until": iso(until)})
    return {m["name"]: (m.get("total_value") or {}).get("value") for m in (d.get("data") or [])}

def gsc(dims, start, end, limit=1000):
    d = call("GOOGLE_SEARCH_CONSOLE_SEARCH_ANALYTICS_QUERY", {"site_url": SITE, "start_date": iso(start), "end_date": iso(end), "dimensions": dims, "row_limit": limit, "data_state": "all"})
    return d.get("rows") or []

def roll(rows):
    c = sum(r.get("clicks", 0) for r in rows); i = sum(r.get("impressions", 0) for r in rows)
    w = sum(r.get("position", 0) * r.get("impressions", 0) for r in rows)
    return {"clicks": c, "impressions": i, "ctr": round(c / i, 4) if i else 0, "position": round(w / i, 1) if i else None}

# Instagram
info = call("INSTAGRAM_GET_USER_INFO", {"ig_user_id": "me", "fields": "id,username,followers_count,media_count"})
series = {**ig_series(D(57), D(28)), **ig_series(D(29), today)}
daily = [series[k] for k in sorted(series) if k <= iso(D(1))][-56:]
media = call("INSTAGRAM_GET_IG_USER_MEDIA", {"ig_user_id": "me", "limit": 40, "since": int(dt.datetime.combine(D(30), dt.time()).timestamp()),
              "fields": "id,caption,media_type,media_product_type,permalink,timestamp,media_url,thumbnail_url,like_count,comments_count,insights.metric(views,reach,saved,shares,total_interactions)"})
posts = []
for m in media.get("data") or []:
    ins = {x["name"]: (x.get("values") or [{}])[0].get("value") for x in ((m.get("insights") or {}).get("data") or [])}
    posts.append({"id": m.get("id"), "date": ct_day(m.get("timestamp")), "ts": m.get("timestamp"), "thumb": m.get("thumbnail_url") or m.get("media_url"), "permalink": m.get("permalink"),
                  "type": "Reel" if m.get("media_product_type") == "REELS" else {"CAROUSEL_ALBUM": "Carousel", "VIDEO": "Video"}.get(m.get("media_type"), "Photo"),
                  "caption": (m.get("caption") or "").split("\n")[0][:90], "_text": m.get("caption") or "", "likes": m.get("like_count"), "comments": m.get("comments_count"),
                  "views": ins.get("views"), "reach": ins.get("reach"), "saved": ins.get("saved"), "shares": ins.get("shares"), "interactions": ins.get("total_interactions")})
instagram = {"username": info.get("username"), "followers": info.get("followers_count"), "daily": daily,
             "last7": ig_totals(D(7), today), "prev7": ig_totals(D(14), D(7)),
             "last28": ig_totals(D(28), today), "prev28": ig_totals(D(56), D(28)), "posts": posts}

# Facebook Page (Kalidy Kia)
PAGE = "294663328040151"
def fb_daily(since, until):
    d = call("FACEBOOK_GET_PAGE_INSIGHTS", {"page_id": PAGE, "period": "day", "since": iso(since), "until": iso(until),
             "metrics": "page_follows,page_daily_follows_unique,page_daily_unfollows_unique,page_media_view,page_total_media_view_unique,page_post_engagements,page_video_views"})
    names = {"page_follows": "followers", "page_daily_follows_unique": "new_follows", "page_daily_unfollows_unique": "unfollows", "page_media_view": "views",
             "page_total_media_view_unique": "viewers", "page_post_engagements": "engagements", "page_video_views": "video_views"}
    out = {}
    for m in (d.get("data") or []):
        k = names.get(m.get("name"))
        if not k: continue
        for v in m.get("values") or []:
            day = (dt.datetime.fromisoformat(v["end_time"].replace("+0000", "+00:00")) - dt.timedelta(days=1)).date().isoformat()
            out.setdefault(day, {"date": day})[k] = v.get("value")
    return out
fbd = fb_daily(D(57), today)
fdaily = [fbd[k] for k in sorted(fbd) if k <= iso(D(1))][-56:]
fsum = lambda rows, k: sum((r.get(k) or 0) for r in rows)
def fbtot(rows): return {k: fsum(rows, k) for k in ("views", "engagements", "video_views", "new_follows", "unfollows")} | {"avg_daily_viewers": round(fsum(rows, "viewers") / len(rows)) if rows else None}
fposts_raw = call("FACEBOOK_GET_PAGE_POSTS", {"page_id": PAGE, "since": iso(D(30)), "limit": 100,
                  "fields": "id,created_time,message,permalink_url,full_picture,attachments{media_type},shares,reactions.summary(total_count).limit(0),comments.summary(true).limit(0),insights.metric(post_media_view,post_total_media_view_unique)"})
def _fbtype(p):
    mt = (((p.get("attachments") or {}).get("data") or [{}])[0].get("media_type") or "").lower()
    if "/reel/" in (p.get("permalink_url") or ""): return "Reel"
    return {"video": "Video", "album": "Album", "photo": "Image", "link": "Link", "share": "Share"}.get(mt, "Text" if not p.get("full_picture") else "Image")
fposts = []
for p in fposts_raw.get("data") or []:
    ins = {}
    for x in ((p.get("insights") or {}).get("data") or []):
        v = (x.get("values") or [{}])[0].get("value")
        if v and not ins.get(x.get("name")): ins[x.get("name")] = v
    r = ((p.get("reactions") or {}).get("summary") or {}).get("total_count") or 0
    c = ((p.get("comments") or {}).get("summary") or {}).get("total_count") or 0
    sh = (p.get("shares") or {}).get("count") or 0
    fposts.append({"id": p.get("id"), "date": ct_day(p.get("created_time")), "ts": p.get("created_time"), "thumb": p.get("full_picture"), "permalink": p.get("permalink_url"), "caption": (p.get("message") or "").split("\n")[0][:90], "_text": p.get("message") or "",
                   "type": _fbtype(p),
                   "views": ins.get("post_media_view"), "viewers": ins.get("post_total_media_view_unique"), "reactions": r, "comments": c, "shares": sh, "interactions": r + c + sh})
facebook = {"page": "Kalidy Kia", "followers": (fdaily[-1].get("followers") if fdaily else None), "daily": fdaily,
            "last7": fbtot(fdaily[-7:]), "prev7": fbtot(fdaily[-14:-7]), "last28": fbtot(fdaily[-28:]), "prev28": fbtot(fdaily[-56:-28]), "posts": fposts}

# Google Search Console (data runs about 2 days behind)
end = D(1)
gd = gsc(["date"], end - dt.timedelta(days=55), end)
search = {"site": "kalidykia.com",
          "daily": [{"date": r["keys"][0], "clicks": r["clicks"], "impressions": r["impressions"], "ctr": round(r["ctr"], 4), "position": round(r["position"], 1)} for r in gd],
          "last28": roll([r for r in gd if r["keys"][0] > iso(end - dt.timedelta(days=28))]),
          "prev28": roll([r for r in gd if r["keys"][0] <= iso(end - dt.timedelta(days=28))]),
          "queries": [{"query": r["keys"][0], "clicks": r["clicks"], "impressions": r["impressions"], "position": round(r["position"], 1)} for r in gsc(["query"], end - dt.timedelta(days=27), end, 15)],
          "pages": [{"page": r["keys"][0], "clicks": r["clicks"], "impressions": r["impressions"]} for r in gsc(["page"], end - dt.timedelta(days=27), end, 10)]}

# ---- Paid: Kalidy Kia ad account (read-only Meta Ads connection; reports only, never creates or changes ads) ----
AD_ACCOUNT = "act_1756628482698408"   # 2026-12-30: the Kalidy Kia account that actually spends (act_228763914490881 is empty)
ads = {"account": AD_ACCOUNT, "name": "Kalidy Kia", "monthly": [], "ads": [], "lifetime_spent": None}
try:
    acct = call("METAADS_GET_OBJECT", {"object_id": AD_ACCOUNT, "fields": ["amount_spent", "currency", "account_status"]})
    ads["lifetime_spent"] = round(float(acct.get("amount_spent") or 0) / 100, 2) if acct else None   # Meta reports cents
    m = call("METAADS_GET_INSIGHTS", {"object_id": AD_ACCOUNT, "level": "account", "time_increment": "monthly",
                                      "time_range": {"since": iso(D(365)), "until": iso(today)}, "fields": ["spend", "reach", "impressions", "clicks", "date_start"]})
    ads["monthly"] = [{"month": r.get("date_start", "")[:7], "spend": float(r.get("spend") or 0), "reach": int(r.get("reach") or 0),
                       "impressions": int(r.get("impressions") or 0), "clicks": int(r.get("clicks") or 0)} for r in (m.get("data") if isinstance(m, dict) else m) or []]
    rows = call("METAADS_GET_INSIGHTS", {"object_id": AD_ACCOUNT, "level": "ad", "time_range": {"since": iso(D(90)), "until": iso(today)},
                                         "fields": ["ad_id", "ad_name", "campaign_name", "objective", "spend", "reach", "impressions", "clicks", "actions", "date_start", "date_stop"],
                                         "breakdowns": ["publisher_platform"], "limit": 500})
    for r in (rows.get("data") if isinstance(rows, dict) else rows) or []:
        acts = {a.get("action_type"): int(float(a.get("value") or 0)) for a in r.get("actions") or []}
        ads["ads"].append({"ad_id": r.get("ad_id"), "ad": r.get("ad_name"), "campaign": r.get("campaign_name"), "objective": r.get("objective"),
                           "platform": r.get("publisher_platform"), "spend": float(r.get("spend") or 0), "reach": int(r.get("reach") or 0),
                           "clicks": int(r.get("clicks") or 0), "link_clicks": acts.get("link_click", 0), "messages": acts.get("onsite_conversion.messaging_conversation_started_7d", 0),
                           "leads": acts.get("lead", 0),
                           "engagement": acts.get("post_engagement", 0), "from": r.get("date_start"), "to": r.get("date_stop")})
    # 2026-12-30: where each ad's leads and spend came from (Oklahoma vs elsewhere), and which post it boosts
    reg = call("METAADS_GET_INSIGHTS", {"object_id": AD_ACCOUNT, "level": "ad", "time_range": {"since": iso(D(90)), "until": iso(today)},
                                        "fields": ["ad_id", "spend", "actions"], "breakdowns": ["region"], "limit": 1000})
    ads["by_region"] = {}
    for r in (reg.get("data") if isinstance(reg, dict) else reg) or []:
        acts = {a.get("action_type"): int(float(a.get("value") or 0)) for a in r.get("actions") or []}
        g = ads["by_region"].setdefault(r.get("ad_id"), {"ok_spend": 0.0, "ok_leads": 0, "other_spend": 0.0, "other_leads": 0, "top_regions": {}})
        side = "ok" if r.get("region") == "Oklahoma" else "other"
        g[side + "_spend"] = round(g[side + "_spend"] + float(r.get("spend") or 0), 2)
        g[side + "_leads"] += acts.get("onsite_conversion.lead_grouped", acts.get("lead", 0))
        if acts.get("onsite_conversion.lead_grouped"): g["top_regions"][r.get("region")] = g["top_regions"].get(r.get("region"), 0) + acts["onsite_conversion.lead_grouped"]
    al = call("METAADS_LIST_ADS", {"ad_account_id": AD_ACCOUNT, "limit": 100, "fields": "id,name,effective_status,created_time,creative{effective_object_story_id,effective_instagram_media_id,body,title,object_story_spec}"})
    ads["ad_posts"] = {a["id"]: {"status": a.get("effective_status"), "fb_post": (a.get("creative") or {}).get("effective_object_story_id"),
                                 "ig_media": (a.get("creative") or {}).get("effective_instagram_media_id"), "created": (a.get("created_time") or "")[:10],
                                 "text": " ".join(str((a.get("creative") or {}).get(k) or "") for k in ("title", "body")) + " " + json.dumps((a.get("creative") or {}).get("object_story_spec") or {})}
                       for a in ((al.get("data") if isinstance(al, dict) else al) or [])}
except Exception as e:
    errors.append({"ads": str(e)[:200]})

# ---- Link each dashboard post code to its live Facebook / Instagram post ----
import difflib, re as _re
def _get(url):
    r = urllib.request.Request(url, headers={"apikey": KEY, "Cache-Control": "no-cache"})
    return json.loads(urllib.request.urlopen(r, timeout=30).read())
def _norm(t): return _re.sub(r"[^a-z0-9$ ]+", " ", (t or "").lower()).split()
def _sim(a, b):
    a, b = " ".join(_norm(a)[:40]), " ".join(_norm(b)[:40])
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0
def _anchor(title, code, text):
    """1.0 when a hand-written caption still names the vehicle (year + make + model) or the stock number."""
    t = " ".join(_norm(text)); words = _norm(title or "")
    veh = " ".join(words[:3]) if len(words) >= 3 and words[0].isdigit() else ""
    return 1.0 if (veh and veh in t) else 0.0
def _full(a, b):
    a, b = " ".join(_norm(a)), " ".join(_norm(b))
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0
# ---- Matching a draft to a live post (2026-12-30): caption AND cars AND picture, not the caption alone.
# A 3-Row SUVs post was taken for "Under $300 a Month" on caption wording; the cars and the cover were different.
_VRE = _re.compile(r"\b((?:19|20)\d\d)\s+([A-Z][A-Za-z-]+)\s+([A-Z0-9][A-Za-z0-9-]+)")
_SRE = _re.compile(r"Stock\s*#?\s*([A-Z]{1,4}\d{3,6}[A-Z]{0,3})")
def _ymm(t): return {f"{y} {mk.lower()} {md.lower()}" for y, mk, md in _VRE.findall(t or "")}
def _vsim(caps, text):
    """Share of cars in common: by stock number when both sides name stock numbers, else by year make model.
    None = the draft names no cars (reviews, deliveries)."""
    ds = set().union(*[set(_SRE.findall(c or "")) for c in caps]) if caps else set()
    ls = set(_SRE.findall(text or ""))
    if ds and ls: return len(ds & ls) / len(ds | ls)
    d = set().union(*[_ymm(c) for c in caps]) if caps else set(); l = _ymm(text)
    if not d: return None
    return len(d & l) / len(d | l) if l else 0.0
_HC, _IM = {}, {}
def _img(url):
    if not url: return None
    if url not in _IM:
        try:
            import io
            from PIL import Image
            b = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read()
            _IM[url] = Image.open(io.BytesIO(b)).convert("L")
        except Exception:
            _IM[url] = None
    return _IM[url]
def _hash(im):
    im = im.resize((17, 16)); px = list(im.getdata()); h = 0   # 256-bit difference hash
    for r in range(16):
        for c in range(16): h = (h << 1) | (px[r * 17 + c] > px[r * 17 + c + 1])
    return h
def _fit(im, ar):
    """2026-12-31: Facebook/Instagram sometimes show a post's picture cropped to 3:4 (the Lincoln on Dec 30 was missed because
    of it: 0.89 uncropped, 0.96-0.98 cropped). Crop the draft's cover to the live picture's shape, centred, before comparing."""
    w, h = im.size
    if abs(w / h - ar) < 0.01: return im
    if w / h > ar: nw = int(h * ar); return im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    nh = int(w / ar); return im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
def _dhash(url, ar=None):
    key = (url, round(ar, 3) if ar else None)
    if key not in _HC:
        im = _img(url)
        _HC[key] = None if im is None else _hash(_fit(im, ar) if ar else im)
    return _HC[key]
def _imsim(urls, url):
    t = _img(url)
    if t is None: return None
    hb, ar = _dhash(url), t.size[0] / t.size[1]
    sims = [1 - bin(ha ^ hb).count("1") / 256 for ha in (_dhash(u, ar) for u in urls) if ha is not None]
    return max(sims) if sims else None
DASH = "https://kalidykia.github.io/kalidy-social/"
def _pick(live, kind, caps, day, title="", taken=(), cars_caps=None, covers=()):
    """Best live post for a draft. Scores caption wording, the cars named (must be the same cars) and the cover
    picture; returns (post, combined score, parts)."""
    best, key, score, parts = None, None, 0, {}
    for lp in live:
        if lp.get("id") in taken: continue
        try: gap = (dt.date.fromisoformat(lp["date"]) - dt.date.fromisoformat(day)).days
        except Exception: continue
        if not -1 <= gap <= 7: continue
        cap = max([_sim(c, lp.get("_text")) for c in caps if c] + [0])
        veh = _vsim(cars_caps or caps, lp.get("_text"))
        if veh is not None and veh < 0.5 and cap < 0.9: continue          # different cars = a different post
        if cap < 0.45 and _anchor(title, "", lp.get("_text")) and (veh is None or veh >= 0.8): cap = 0.9
        if cap < 0.3 and (veh or 0) < 0.8: continue
        img = _imsim(covers, lp.get("thumb")) if covers else None
        # pictures of our own template look alike (~0.75-0.85); the same cover is 0.95+. Scale so only a real match counts.
        imgn = None if img is None else max(0.0, min(1.0, (img - 0.8) / 0.15))
        w = [(cap, 0.4)] + ([(veh, 0.4)] if veh is not None else []) + ([(imgn, 0.3)] if imgn is not None else [])
        sc = sum(a * b for a, b in w) / sum(b for _, b in w)
        k = (round(sc, 2), max([_full(c, lp.get("_text")) for c in caps if c] + [0]), -abs(gap))
        if sc >= 0.45 and (key is None or k > key):
            best, key, score, parts = lp, k, sc, {"caption": round(cap, 2), "cars": None if veh is None else round(veh, 2), "picture": None if img is None else round(img, 2)}
    return (best, round(score, 2), parts) if best else (None, 0, {})
def _bad_auto(cur, lst, vs):
    """2026-12-30: an earlier automatic match whose cars don't match the draft's newest caption is dropped and re-picked."""
    lp = next((x for x in lst if x.get("id") == cur.get("id")), None)
    if not lp: return False
    lc = (vs[-1].get("caption") or {})
    v = _vsim([lc.get("fb"), lc.get("ig")], lp.get("_text"))
    return v is not None and v < 0.5
def _metrics(lp, kind):
    if kind == "facebook": return {k: lp.get(k) for k in ("id", "permalink", "date", "ts", "type", "views", "viewers", "reactions", "comments", "shares", "interactions")}
    return {k: lp.get(k) for k in ("id", "permalink", "date", "ts", "type", "views", "reach", "likes", "comments", "saved", "shares", "interactions")}
def _by_url(live, url):
    u = (url or "").rstrip("/")
    for lp in live:
        pl = (lp.get("permalink") or "").rstrip("/")
        if pl and (pl == u or pl.split("/")[-1] == u.split("/")[-1] or (lp.get("id") and str(lp["id"]).split("_")[-1] in u)): return lp
    return None
def _ct(ts):
    try: return dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").astimezone(ZoneInfo("America/Chicago"))
    except Exception: return None
post_links = {}
autoposted, flags, capsby = [], [], {}
def _put(table, rid, data):
    body = json.dumps([{"id": rid, "data": data}]).encode()
    urllib.request.urlopen(urllib.request.Request(SUPA.split("/rest/")[0] + "/rest/v1/" + table + "?on_conflict=id", data=body, method="POST", headers={
        "apikey": KEY, "Authorization": "Bearer " + KEY, "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates"}), timeout=30)
try:
    BASE = SUPA.split("/rest/")[0] + "/rest/v1/"
    prev = (_get(BASE + "analytics?id=eq.latest&select=data") or [{}])[0].get("data") or {}
    post_links = prev.get("post_links") or {}
    manual = {r["id"][5:]: r.get("data") or {} for r in _get(BASE + "analytics?id=like.link:*&select=id,data")}
    statuses = {r["id"]: r.get("data") or {} for r in _get(BASE + "posts?select=id,data")}
    dash = json.loads(urllib.request.urlopen("https://kalidykia.github.io/kalidy-social/posts.json?t=" + str(int(dt.datetime.now().timestamp())), timeout=30).read())
    live = {"facebook": fposts, "instagram": posts}
    for p in dash.get("posts", []):
        code = p.get("code")
        if not code or not p.get("real"): continue
        st = statuses.get(p["id"]) or {}
        rec = post_links.get(code) or {}
        rec.update({"post_id": p["id"], "title": p.get("title"), "type": p.get("type"), "status": st.get("status")})
        if st.get("status") == "posted" and st.get("at"): rec["posted_at"] = st["at"][:10]
        vs = p.get("versions") or [{}]
        cap = (vs[-1].get("caption") or p.get("caption") or {})
        allcaps = [v.get("caption") or {} for v in reversed(vs)] or [p.get("caption") or {}]
        planned = min(p.get("date") or "9999", st.get("on") or "9999")
        capsby[code] = (p.get("title"), [t for c in allcaps for t in (c.get("fb"), c.get("ig")) if t])
        for kind, ck in (("facebook", "fb"), ("instagram", "ig")):
            m = manual.get(code, {}).get(kind)
            cur = rec.get(kind) or {}
            if not m and cur.get("id") and cur.get("method", "auto") == "auto" and _bad_auto(cur, live[kind], vs):
                rec.pop(kind, None); cur = {}   # 2026-12-30: an old automatic match with different cars is dropped, then re-picked
            if m == "":  # manually cleared
                rec.pop(kind, None); continue
            if m:
                lp = _by_url(live[kind], m)
                rec[kind] = (_metrics(lp, kind) if lp else {**{k: cur.get(k) for k in cur if cur.get("permalink") == m}, "permalink": m}) | {"method": "manual"}
            elif cur.get("id"):
                # already matched: refresh numbers while the post is still in the 30-day window
                lp = next((x for x in live[kind] if x.get("id") == cur["id"]), None)
                if lp: rec[kind] = _metrics(lp, kind) | {"method": cur.get("method", "auto"), "score": cur.get("score"), **({"match": cur["match"]} if cur.get("match") else {})}
            elif st.get("status") != "denied" and planned <= iso(today):
                taken = {r.get(kind, {}).get("id") for c2, r in post_links.items() if c2 != code}
                caps = [c.get(x) for c in allcaps for x in (ck, "fb" if ck == "ig" else "ig")]
                lcap = vs[-1].get("caption") or {}
                covers = [DASH + v["slides"][0] for v in reversed(vs) if v.get("slides")][:3]
                lp, sc, parts = _pick(live[kind], kind, caps, planned, p.get("title"), taken, [lcap.get("fb"), lcap.get("ig")], covers)
                if lp: rec[kind] = _metrics(lp, kind) | {"method": "auto", "score": sc, "match": parts}
        # the day it really went out = earliest matched platform post (Central time), not the day it was marked Posted
        days = sorted(rec[k]["date"] for k in ("facebook", "instagram") if (rec.get(k) or {}).get("date"))
        tss = sorted(t for t in (_ct((rec.get(k) or {}).get("ts")) for k in ("facebook", "instagram")) if t)
        if not days:   # 2026-12-30: a dropped wrong match must not leave a "posted" date behind
            for k in ("posted_on", "posted_time", "posted_sort"): rec.pop(k, None)
            if st.get("posted_on") and st.get("status") != "posted":
                try: _put("posts", p["id"], {k: v for k, v in st.items() if k != "posted_on"}); statuses[p["id"]] = {k: v for k, v in st.items() if k != "posted_on"}
                except Exception as e: errors.append({"posted_on": f"{code}: {str(e)[:120]}"})
        if tss:
            rec["posted_time"] = tss[0].strftime("%-I:%M %p"); rec["posted_sort"] = tss[0].strftime("%H:%M")
        if days:
            rec["posted_on"] = days[0]
            if st.get("posted_on") != days[0]:
                try:
                    body = json.dumps([{"id": p["id"], "data": dict(st, posted_on=days[0])}]).encode()
                    urllib.request.urlopen(urllib.request.Request(BASE + "posts?on_conflict=id", data=body, method="POST", headers={
                        "apikey": KEY, "Authorization": "Bearer " + KEY, "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates"}), timeout=30)
                except Exception as e:
                    errors.append({"posted_on": f"{code}: {str(e)[:120]}"})
        # ---- Posted check (2026-12-29): a draft found live on Facebook/Instagram is Posted, whether or not
        # anyone marked it. Strong match (caption ≥ 0.6 or the vehicle named) = marked automatically;
        # a weaker one is only flagged for a person.
        if days and st.get("status") not in ("posted", "denied"):
            sc = max((rec[k].get("score") or 0) for k in ("facebook", "instagram") if rec.get(k))
            # strong = a person linked it, or wording, cars and picture agree (the same cars when the post has cars,
            # and the cover picture when it could be compared)
            def _ok(m):
                m = m or {}
                return ((m.get("cars") is None or m["cars"] >= 0.8) and (m.get("picture") is None or m["picture"] >= 0.92)
                        and (m.get("caption") or 0) >= 0.45)
            strong = any((rec.get(k) or {}).get("method") == "manual" for k in ("facebook", "instagram")) or \
                     (sc >= 0.6 and any(_ok((rec.get(k) or {}).get("match")) for k in ("facebook", "instagram") if rec.get(k)))
            # which version went out: the one whose caption is closest to the live text
            txt = next((lp.get("_text") for k in ("facebook", "instagram") if rec.get(k) for lp in live[k] if lp.get("id") == rec[k].get("id")), "")
            pv = max(reversed(vs), key=lambda v: max(_full((v.get("caption") or {}).get(x), txt) for x in ("fb", "ig"))).get("v") if txt else st.get("v")
            where = " and ".join(k.title() for k in ("facebook", "instagram") if rec.get(k))
            when = dt.datetime.strptime(days[0], "%Y-%m-%d").strftime("%a %b %-d") + (" at " + rec["posted_time"] if rec.get("posted_time") else "")
            if strong:
                note = f"Found on {where} ({when}) but not marked Posted, so the morning check marked it."
                if st.get("status") == "revisions": note += " It went out while marked Needs changes."
                if planned < days[0]: note += f" It had been carried over from {dt.date.fromisoformat(planned).strftime('%a %b %-d')}."
                newst = {k: v for k, v in st.items() if k != "check"} | {"status": "posted", "by": "Morning check", "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                         "v": pv, "posted_on": days[0], "auto_posted": {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "was": st.get("status") or "pending", "note": note, "score": sc}}
                try:
                    _put("posts", p["id"], newst)
                    _put("comments", "auto-" + p["id"], {"id": "auto-" + p["id"], "kind": "status", "post": p["id"], "from": st.get("status") or "pending", "to": "posted",
                                                          "by": "Morning check", "at": newst["at"], "v": pv, "text": note})
                    statuses[p["id"]] = newst; rec["status"] = "posted"; rec["posted_at"] = days[0]
                    autoposted.append({"code": code, "post": p["id"], "title": p.get("title"), "note": note})
                except Exception as e:
                    errors.append({"auto_posted": f"{code}: {str(e)[:120]}"})
            else:
                flags.append({"code": code, "post": p["id"], "title": p.get("title"), "kind": "maybe_posted",
                              "text": f"Possibly already posted on {where} ({when}); the caption, cars or picture only partly match. Check it and mark Posted if it is."})
        elif st.get("status") == "posted" and not days and (st.get("posted_on") or (st.get("at") or "")[:10]) < iso(D(1)):
            flags.append({"code": code, "post": p["id"], "title": p.get("title"), "kind": "posted_not_found",
                          "text": "Marked Posted but not found on Facebook or Instagram. Paste the post link on its card if it went out."})
        post_links[code] = rec
except Exception as e:
    errors.append({"post_links": str(e)[:200]})
unplanned = []
try:
    linked = {(k, (r.get(k) or {}).get("id")) for r in post_links.values() for k in ("facebook", "instagram")}
    for kind, lst in (("instagram", posts), ("facebook", fposts)):
        for lp in lst:
            if (kind, lp.get("id")) in linked or not lp.get("date") or lp["date"] < iso(D(14)): continue
            t = _ct(lp.get("ts"))
            twin = next((u for u in unplanned if kind not in u and u["date"] == lp["date"] and _sim(u["_text"], lp.get("_text")) >= 0.6), None)
            entry = twin or {"date": lp["date"], "time": t.strftime("%-I:%M %p") if t else "", "sort": t.strftime("%H:%M") if t else "",
                             "caption": lp.get("caption") or "", "thumb": lp.get("thumb"), "_text": lp.get("_text") or "", "id": "m-" + str(lp.get("id"))}
            entry[kind] = _metrics(lp, kind) | {"text": lp.get("_text") or ""}
            if not entry.get("thumb"): entry["thumb"] = lp.get("thumb")
            if not twin:
                # a "manual" post that is really one of our drafts going out a second time (or a draft we couldn't link)
                rep = max(((c, max(_sim(t, lp.get("_text")) for t in ts)) for c, (_, ts) in capsby.items() if ts), key=lambda x: x[1], default=(None, 0))
                if rep[1] >= 0.6:
                    entry["repeat_of"] = rep[0]
                    first = next((post_links[rep[0]].get(k, {}).get("date") for k in ("facebook", "instagram") if (post_links.get(rep[0]) or {}).get(k)), None)
                    flags.append({"code": rep[0], "post": (post_links.get(rep[0]) or {}).get("post_id"), "title": capsby[rep[0]][0], "kind": "posted_twice" if first else "unlinked_copy",
                                  "text": (f"Went out again on {lp['date']} (first posted {first})." if first else f"A post on {lp['date']} matches this draft but couldn't be linked automatically. Paste its link on the card.")})
                unplanned.append(entry)
    for u in unplanned: u.pop("_text", None)
    unplanned.sort(key=lambda u: (u["date"], u["sort"]))
except Exception as e:
    errors.append({"unplanned": str(e)[:200]})

# ---- Post ranking (Marketing 2026-12-24): one score per post, Facebook + Instagram added together.
# Each refresh saves a snapshot of every recent platform post (analytics row id "post_history"), so posts can be
# compared at the same age: 72 hours and 7 days after they went up. Score = 40% reach + 40% engagement rate
# + 20% high-value actions (shares, saves, comments), each as an index where 100 = the page's median post.
RANK_W = {"reach": .4, "er": .4, "hv": .2}
rankings = {}
try:
    BASE = SUPA.split("/rest/")[0] + "/rest/v1/"
    hist = ((_get(BASE + "analytics?id=eq.post_history&select=data") or [{}])[0].get("data") or {})
    now_utc = dt.datetime.now(dt.timezone.utc); stamp = now_utc.isoformat(timespec="seconds")
    def _snap(lp, kind):
        if kind == "facebook": return [stamp, lp.get("views"), lp.get("viewers"), lp.get("interactions"), (lp.get("comments") or 0) + (lp.get("shares") or 0)]
        return [stamp, lp.get("views"), lp.get("reach"), lp.get("interactions"), (lp.get("comments") or 0) + (lp.get("saved") or 0) + (lp.get("shares") or 0)]
    live_by = {}
    for kind, lst in (("facebook", fposts), ("instagram", posts)):
        for lp in lst:
            if not lp.get("id") or not lp.get("date") or lp["date"] < iso(D(35)): continue
            key = f"{kind}:{lp['id']}"; live_by[key] = lp
            h = hist.setdefault(key, {"ts": lp.get("ts"), "s": []}); h["ts"] = lp.get("ts")
            h["s"].append(_snap(lp, kind)); h["s"] = h["s"][-90:]
    hist = {k: v for k, v in hist.items() if (v.get("ts") or "")[:10] >= iso(D(40))}
    urllib.request.urlopen(urllib.request.Request(SUPA, method="POST", data=json.dumps({"id": "post_history", "data": hist}).encode(),
        headers={"apikey": KEY, "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates,return=minimal"}), timeout=30)
    def _utc(ts):
        try: return dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")
        except Exception:
            try: return dt.datetime.fromisoformat(ts)
            except Exception: return None
    def at_age(key, hours):
        """Numbers for one platform post at the given age: the first snapshot taken at or after it."""
        h = hist.get(key); t0 = _utc((h or {}).get("ts") or "")
        if not h or not t0 or not h["s"]: return None
        target = t0 + dt.timedelta(hours=hours)
        for sn in h["s"]:
            t = _utc(sn[0])
            if t and t >= target:
                return {"views": sn[1] or 0, "reach": sn[2] or 0, "inter": sn[3] or 0, "hv": sn[4] or 0,
                        "growing": False, "approx": (t - target).total_seconds() > 18 * 3600}
        sn = h["s"][-1]
        return {"views": sn[1] or 0, "reach": sn[2] or 0, "inter": sn[3] or 0, "hv": sn[4] or 0, "growing": True, "approx": False}
    items = []
    for code, rec in post_links.items():
        keys = [f"{k}:{rec[k]['id']}" for k in ("facebook", "instagram") if (rec.get(k) or {}).get("id")]
        if not keys or not rec.get("posted_on"): continue
        lp0 = next((live_by.get(k) for k in keys if live_by.get(k)), {}) or {}
        items.append({"key": code, "kind": "system", "code": code, "title": rec.get("title"), "type": rec.get("type"),
                      "date": rec.get("posted_on"), "time": rec.get("posted_time"), "sort": rec.get("posted_sort"), "keys": keys,
                      "thumb": next((live_by[k].get("thumb") for k in keys if k.startswith("instagram") and live_by.get(k)), None) or lp0.get("thumb"),
                      "links": {k.split(":")[0]: (rec[k.split(":")[0]] or {}).get("permalink") for k in keys}})
    for u in unplanned:
        keys = [f"{k}:{u[k]['id']}" for k in ("facebook", "instagram") if (u.get(k) or {}).get("id")]
        t = (u.get("instagram") or u.get("facebook") or {}).get("type") or ""
        items.append({"key": u.get("id"), "kind": "manual", "title": (u.get("caption") or "Manual post")[:70], "type": None,
                      "kind_label": {"Photo": "Image", "Album": "Carousel"}.get(t, t), "date": u["date"], "time": u.get("time"), "sort": u.get("sort"),
                      "keys": keys, "thumb": u.get("thumb"), "links": {k.split(":")[0]: (u[k.split(":")[0]] or {}).get("permalink") for k in keys}})
    for it in items:
        for lab, hrs in (("h72", 72), ("d7", 168)):
            parts = [x for x in (at_age(k, hrs) for k in it["keys"]) if x]
            if not parts: continue
            m = {k: sum(p[k] for p in parts) for k in ("views", "reach", "inter", "hv")}
            m["er"] = round(m["inter"] / m["reach"], 4) if m["reach"] else 0
            m["growing"] = any(p["growing"] for p in parts); m["approx"] = any(p["approx"] for p in parts)
            it[lab] = m
        it.pop("keys", None)
    # baseline: median of every ranked post's 7-day (or latest) numbers over the last 8 weeks, so 100 = a typical post
    import statistics
    for lab in ("h72", "d7"):
        pool = [it[lab] for it in items if it.get(lab) and it["date"] >= iso(D(56))]
        med = {k: (statistics.median([p[k] for p in pool]) if pool else 0) for k in ("reach", "er", "hv")}
        for it in items:
            m = it.get(lab)
            if not m: continue
            idx = {k: (round(100 * m[k] / med[k]) if med[k] else 100) for k in ("reach", "er", "hv")}
            m["idx"] = idx; m["score"] = round(sum(RANK_W[k] * idx[k] for k in RANK_W))
        rankings.setdefault("median", {})[lab] = med
    # ---- What's working: average score by post feature, over every ranked post (Marketing 2026-12-24).
    # "Leads" are approximated by comments + shares + saves until posts carry tracking links.
    byc = {p.get("code"): p for p in (dash.get("posts", []) if "dash" in globals() else [])}
    TYPES = {1: "Inventory slideshow", 2: "Vehicle highlight", 3: "Deliveries", 4: "Reviews", 5: "New car $0 down lease"}
    def feats(it):
        f = {}
        if it["kind"] == "manual":
            f["Post type"] = "Manual"; f["Format"] = it.get("kind_label") or "Other"
        else:
            p = byc.get(it["code"]) or {}; a = ((p.get("versions") or [{}])[-1].get("attrs") or {})
            f["Post type"] = TYPES.get(it.get("type"), "Other")
            f["Format"] = "Carousel" if (p.get("slides_n") or 1) > 1 else "Image"
            if a.get("price_mode"): f["Price shown as"] = {"monthly": "Monthly payment", "price": "Sale price"}.get(a["price_mode"], a["price_mode"])
            if a.get("banner"): f["Cover banner"] = "Bigfoot" if "bigfoot" in a["banner"] else "Sabih & Corey" if "owners" in a["banner"] else a["banner"].replace("_", " ").title()
            f["Theme"] = "Holiday" if a.get("motif") in ("christmas", "winter") else "Regular"
            if a.get("background"): f["Background"] = a["background"]
        hh = int((it.get("sort") or "0:0").split(":")[0] or 0)
        f["Time posted"] = "Morning (before 11)" if hh < 11 else "Midday (11-2)" if hh < 14 else "Afternoon (2-5)" if hh < 17 else "Evening (after 5)"
        f["Day"] = dt.date.fromisoformat(it["date"]).strftime("%A")
        return f
    pool = [it for it in items if (it.get("h72") or it.get("d7"))]
    for it in pool: it["feats"] = feats(it)
    def sc(it): return (it.get("h72") or it.get("d7"))["score"]
    def hv(it): return (it.get("h72") or it.get("d7"))["hv"]
    overall = round(statistics.mean([sc(i) for i in pool])) if pool else 0
    weeks = len({tuple(dt.date.fromisoformat(i["date"]).isocalendar()[:2]) for i in pool})
    groups = []
    for dim in sorted({k for i in pool for k in i["feats"]}):
        vals = {}
        for i in pool:
            if dim in i["feats"]: vals.setdefault(i["feats"][dim], []).append(i)
        for g, its in vals.items():
            groups.append({"dim": dim, "group": g, "n": len(its), "score": round(statistics.mean([sc(i) for i in its])),
                           "hv": round(statistics.mean([hv(i) for i in its]), 1)})
    conf = "early read" if len(pool) < 20 or weeks < 4 else "growing" if len(pool) < 40 or weeks < 8 else "solid"
    findings = []
    for dim in sorted({g["dim"] for g in groups}):
        gs = sorted([g for g in groups if g["dim"] == dim and g["n"] >= 2], key=lambda g: -g["score"])
        if len(gs) < 2: continue
        top, low = gs[0], gs[-1]
        if top["score"] - low["score"] >= 20:
            findings.append({"dim": dim, "gap": top["score"] - low["score"], "text": f"{dim}: {top['group']} posts average {top['score']} vs {low['score']} for {low['group']} ({top['n']} vs {low['n']} posts)",
                             "leads": f"{top['hv']} vs {low['hv']} comments/shares/saves per post"})
    findings.sort(key=lambda x: -x["gap"])
    rankings["insights"] = {"posts": len(pool), "weeks": weeks, "overall": overall, "confidence": conf, "groups": groups, "findings": findings[:6],
                            "min_note": "Conclusions firm up after about 4 weeks and 20+ posts; groups need at least 2 posts to be compared."}
    for it in items: it.pop("feats", None)
    rankings.update(weights=RANK_W, generated=stamp, items=sorted([i for i in items if i["date"] >= iso(D(21))], key=lambda i: (i["date"], i.get("sort") or "")))
except Exception as e:
    errors.append({"rankings": str(e)[:200]})

# ---- Ad results per post (2026-12-30): spend, clicks and leads of every ad that boosts one of our posts
try:
    _byid = {}
    for c, r in post_links.items():
        for k in ("facebook", "instagram"):
            i = str((r.get(k) or {}).get("id") or "")
            if i: _byid[i] = c; _byid[i.split("_")[-1]] = c
    for ad_id, ap in (ads.get("ad_posts") or {}).items():
        c = _byid.get(str(ap.get("fb_post") or "")) or _byid.get(str(ap.get("fb_post") or "").split("_")[-1]) or _byid.get(str(ap.get("ig_media") or ""))
        if not c:   # an ad made as a new ad (not "boost this post"): match it to the post with the same cars, posted up to 14 days before
            best = None
            for code_, r in post_links.items():
                pdate = r.get("posted_on") or ""
                if not pdate or not ap.get("created") or not (iso(dt.date.fromisoformat(ap["created"]) - dt.timedelta(days=14)) <= pdate <= ap["created"]): continue
                vs_ = (capsby.get(code_) or (None, []))[1]
                v = _vsim(vs_, ap.get("text")) if vs_ else None
                if v is not None and v >= 0.8 and (best is None or pdate > best[1]): best = (code_, pdate)
            c = best[0] if best else None
        if not c: continue
        rows_ = [x for x in ads["ads"] if x["ad_id"] == ad_id]
        g = (ads.get("by_region") or {}).get(ad_id, {})
        post_links[c].setdefault("ads", {})[ad_id] = {"status": ap.get("status"), "spend": round(sum(x["spend"] for x in rows_), 2),
            "link_clicks": sum(x["link_clicks"] for x in rows_), "leads": sum(x.get("leads", 0) for x in rows_),
            "ok_leads": g.get("ok_leads"), "ok_spend": g.get("ok_spend"), "other_leads": g.get("other_leads")}
except Exception as e:
    errors.append({"ad_posts": str(e)[:200]})

# ---- Cars in recent live posts (2026-12-30): the morning check warns when a draft's cars already went out
recent_cars = []
_idcode = {str((r.get(k) or {}).get("id")): c for c, r in post_links.items() for k in ("facebook", "instagram") if (r.get(k) or {}).get("id")}
for kind, lst in (("facebook", fposts), ("instagram", posts)):
    for lp in lst:
        if not lp.get("date") or lp["date"] < iso(D(21)): continue
        t = lp.get("_text") or ""
        st_, ym = sorted(set(_SRE.findall(t))), sorted(_ymm(t))
        if st_ or ym:
            recent_cars.append({"kind": kind, "id": lp.get("id"), "date": lp["date"], "permalink": lp.get("permalink"), "code": _idcode.get(str(lp.get("id"))),
                                "caption": (t.split("\n")[0])[:80], "stocks": st_, "cars": ym})
for lst in (posts, fposts):
    for lp in lst: lp.pop("_text", None)

doc = {"updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "as_of": iso(today),
       "sources": {"instagram": "ok" if info else "error", "search_console": "ok" if gd else "error", "facebook": "ok" if fdaily else "error", "google_business": "csv_pending"},
       "instagram": instagram, "facebook": facebook, "search": search, "post_links": post_links, "recent_cars": recent_cars, "unplanned": unplanned, "rankings": rankings, "ads": ads, "errors": errors,
       "postcheck": {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "auto_posted": autoposted, "flags": flags}}

req = urllib.request.Request(SUPA, method="POST", data=json.dumps({"id": "latest", "data": doc}).encode(),
      headers={"apikey": KEY, "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates,return=minimal"})
status = urllib.request.urlopen(req, timeout=30).status
print(json.dumps({"saved": status, "errors": errors, "ig_days": len(daily), "ig_posts": len(posts), "search_days": len(search["daily"]),
                  "followers": instagram["followers"], "fb_followers": facebook["followers"], "fb_days": len(fdaily), "fb_posts": len(fposts), "ads_lifetime_spent": ads.get("lifetime_spent"), "ads_rows": len(ads["ads"]), "linked_posts": {c: [k for k in ("facebook", "instagram") if k in r] for c, r in post_links.items()}, "unplanned": len(unplanned), "auto_posted": [a["code"] for a in autoposted], "flags": [(f["code"], f["kind"]) for f in flags], "ranked": len(rankings.get("items", [])), "ig_last7": instagram["last7"], "search_last28": search["last28"]}))
