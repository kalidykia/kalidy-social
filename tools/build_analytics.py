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
              "fields": "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count,insights.metric(views,reach,saved,shares,total_interactions)"})
posts = []
for m in media.get("data") or []:
    ins = {x["name"]: (x.get("values") or [{}])[0].get("value") for x in ((m.get("insights") or {}).get("data") or [])}
    posts.append({"id": m.get("id"), "date": (m.get("timestamp") or "")[:10], "permalink": m.get("permalink"),
                  "type": "Reel" if m.get("media_product_type") == "REELS" else {"CAROUSEL_ALBUM": "Carousel", "VIDEO": "Video"}.get(m.get("media_type"), "Photo"),
                  "caption": (m.get("caption") or "").split("\n")[0][:90], "likes": m.get("like_count"), "comments": m.get("comments_count"),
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
                  "fields": "id,created_time,message,permalink_url,shares,reactions.summary(total_count).limit(0),comments.summary(true).limit(0),insights.metric(post_media_view,post_total_media_view_unique)"})
fposts = []
for p in fposts_raw.get("data") or []:
    ins = {}
    for x in ((p.get("insights") or {}).get("data") or []):
        v = (x.get("values") or [{}])[0].get("value")
        if v and not ins.get(x.get("name")): ins[x.get("name")] = v
    r = ((p.get("reactions") or {}).get("summary") or {}).get("total_count") or 0
    c = ((p.get("comments") or {}).get("summary") or {}).get("total_count") or 0
    sh = (p.get("shares") or {}).get("count") or 0
    fposts.append({"id": p.get("id"), "date": (p.get("created_time") or "")[:10], "permalink": p.get("permalink_url"), "caption": (p.get("message") or "").split("\n")[0][:90],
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

doc = {"updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "as_of": iso(today),
       "sources": {"instagram": "ok" if info else "error", "search_console": "ok" if gd else "error", "facebook": "ok" if fdaily else "error", "google_business": "csv_pending"},
       "instagram": instagram, "facebook": facebook, "search": search, "errors": errors}

req = urllib.request.Request(SUPA, method="POST", data=json.dumps({"id": "latest", "data": doc}).encode(),
      headers={"apikey": KEY, "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates,return=minimal"})
status = urllib.request.urlopen(req, timeout=30).status
print(json.dumps({"saved": status, "errors": errors, "ig_days": len(daily), "ig_posts": len(posts), "search_days": len(search["daily"]),
                  "followers": instagram["followers"], "fb_followers": facebook["followers"], "fb_days": len(fdaily), "fb_posts": len(fposts), "ig_last7": instagram["last7"], "search_last28": search["last28"]}))
