"""Riyadh barometer updater: runs on GitHub Actions every 3 days.

1. Searches the web per topic with Tavily (free plan: 1,000 credits/month; ~8 credits per run), which returns
   article snippets, plus the official UK travel advice (GOV.UK content API, Open Government Licence).
   If Tavily is unavailable or returns too little, falls back to GDELT headlines (open news database).
2. Gives that material to Gemini (free tier, no search tool needed) with NEUTRAL fact questions.
   Nothing sent mentions the project, the client or our thresholds.
3. Applies OUR rules locally to turn the facts into signal / red-flag statuses and writes data.json.

Safety: a status only changes when Gemini returns a usable answer whose sources are URLs from the
collected material. On any failure the previous status is kept, so a bad run never moves the needle.
Facts (e.g. date of the last strike) are remembered between runs in data.json -> "facts", because
GDELT only reaches back ~3 months while some rules need 6 months.
Signal "peers" tracks whether big luxury brands are back in Riyadh (public news only, no internal data).

Env: GEMINI_API_KEY (required), TAVILY_API_KEY (optional, recommended), GEMINI_MODEL (optional, tried first), USE_SEARCH=1 (optional; needs a
paid-tier key, adds Gemini's own Google Search on top of the collected material).
Test without a key:  python update.py --mock mock_answers.json
"""
import json, os, re, sys, time, html, functools, datetime as dt, urllib.request, urllib.error, urllib.parse

print = functools.partial(print, flush=True)
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data.json")
MODELS = [m for m in [os.environ.get("GEMINI_MODEL"), "gemini-3.5-flash", "gemini-3.8-flash", "gemini-flash-latest",
                      "gemini-3.5-flash-lite", "gemini-flash-lite-latest"] if m]
USE_SEARCH = os.environ.get("USE_SEARCH") == "1"
TODAY = dt.date.today()
UA = {"User-Agent": "barometer-check/1.0"}

# ----------------------------------------------------------------------------- news collection
NEWS = {   # topic -> [(GDELT query, days back)]   (GDELT covers at most ~90 days)
    "security": [('Riyadh (strike OR missile OR drone OR attack)', 90),
                 ('Houthi Saudi (ceasefire OR truce)', 90),
                 ('Saudi (strike OR attack) (tower OR mall OR "business district" OR "commercial district")', 60)],
    "hormuz":   [('Hormuz (transits OR traffic OR shipping OR tankers)', 45),
                 ('PortWatch Hormuz', 90)],
    "flights":  [('Lufthansa Riyadh', 60), ('SWISS Riyadh', 60),
                 ('airlines (resume OR suspend OR suspension) Riyadh', 45)],
    "carriers": [('DHL Saudi', 90), ('FedEx Saudi', 90),
                 ('(UPS OR Aramex) Saudi (suspend OR suspension OR surcharge OR resume)', 90)],
    "insurance": [('"war risk" insurance (Saudi OR Gulf)', 90),
                  ('"political violence" insurance (Saudi OR Gulf OR "Middle East")', 90)],
    "airport":  [('(Riyadh OR Jeddah OR Dammam) airport (closed OR closure OR reopen OR reopened)', 30)],
    "peers":    [('Riyadh (boutique OR store OR mall) (reopen OR reopened OR reopening OR closed OR closure) luxury', 90),
                 ('Riyadh (Cartier OR Rolex OR Omega OR "Louis Vuitton" OR Dior OR Hermes OR Chanel OR "Van Cleef")', 90)],
}
# Tavily: one basic search (1 credit) per entry -> 10 credits per run (~100 a month)
TAVILY = {  # topic -> [(query, topic "news"/"general", days back)]
    "security": [("missile or drone strike hits Riyadh Saudi Arabia", "news", 30),
                 ("Saudi Arabia Houthi ceasefire truce talks", "news", 30)],
    "hormuz":   [("Strait of Hormuz daily ship transits latest IMF PortWatch", "general", 30)],
    "flights":  [("Lufthansa SWISS flights Riyadh resume suspension", "news", 45),
                 ("airlines resume or suspend flights to Riyadh", "news", 21)],
    "carriers": [("DHL FedEx UPS Aramex Saudi Arabia shipping suspension surcharge", "news", 60)],
    "insurance": [("war risk political violence insurance Saudi Arabia property business interruption", "general", 60)],
    "airport":  [("Riyadh Jeddah Dammam airport closed closure reopened", "news", 30)],
    "peers":    [("luxury brands boutiques Riyadh reopen or closed Kingdom Centre Via Riyadh", "news", 60),
                 ("Cartier Rolex Louis Vuitton Dior Hermes Chanel boutique Riyadh reopened", "general", 90)],
}
TAVILY_KEY = os.environ.get("TAVILY_API_KEY", "")

def tavily(query, kind, days, n=8):
    body = {"query": query, "search_depth": "basic", "topic": kind, "max_results": n}
    if kind == "news": body["days"] = days
    else: body["time_range"] = "month" if days <= 31 else "year"
    req = urllib.request.Request("https://api.tavily.com/search", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {TAVILY_KEY}"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        print(f"    Tavily HTTP {e.code}: {e.read().decode(errors='replace')[:160]}"); return []
    except Exception as e:
        print(f"    Tavily error: {e}"); return []
    out = []
    for x in res.get("results", []):
        pd = (x.get("published_date") or "")
        try: pd = dt.datetime.strptime(pd[:25].strip(), "%a, %d %b %Y %H:%M:%S").date().isoformat()
        except Exception: pd = pd[:10] if re.match(r"\d{4}-\d{2}-\d{2}", pd) else "n/a"
        out.append({"date": pd, "outlet": urllib.parse.urlparse(x.get("url", "")).netloc.replace("www.", ""),
                    "title": (x.get("title") or "").strip(),
                    "snippet": re.sub(r"\s+", " ", x.get("content") or "")[:600], "url": x.get("url")})
    return out

_last_gdelt = [0.0]

def get(url, timeout=40):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")

def gdelt(query, days, n=15):
    q = urllib.parse.quote(f"{query} sourcelang:english")
    url = (f"https://api.gdeltproject.org/api/v2/doc/doc?query={q}&mode=ArtList&format=json"
           f"&maxrecords={n}&timespan={days}d&sort=DateDesc")
    for attempt in range(4):
        wait = 6.5 - (time.time() - _last_gdelt[0])      # GDELT asks for one request per 5 s
        if wait > 0: time.sleep(wait)
        _last_gdelt[0] = time.time()
        try:
            t = get(url)
            if t.lstrip().startswith("{"):
                return json.loads(t).get("articles", [])
            print(f"    GDELT busy, retrying ({t[:60]!r})")
            time.sleep(10 * (attempt + 1))
        except Exception as e:
            print(f"    GDELT error: {e}"); time.sleep(8)
    return []

def uk_travel_advice():
    try:
        d = json.loads(get("https://www.gov.uk/api/content/foreign-travel-advice/saudi-arabia"))
        parts = d["details"].get("parts", [])
        warn = next((p for p in parts if "warning" in p["title"].lower()), parts[0] if parts else None)
        body = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", warn["body"]))) if warn else ""
        return {"date": d.get("public_updated_at", "")[:10], "url": "https://www.gov.uk/foreign-travel-advice/saudi-arabia",
                "text": f'UK FCDO travel advice for Saudi Arabia (updated {d.get("public_updated_at","")[:10]}; '
                        f'latest change: {d["details"].get("change_description","").strip()}). '
                        f'"{warn["title"] if warn else ""}" section: {body[:1800]}'}
    except Exception as e:
        print(f"    GOV.UK error: {e}"); return None

def collect(topic):
    seen, items = set(), []
    def add(x):
        if x.get("url") and x["url"] not in seen:
            seen.add(x["url"]); items.append(x)
    if TAVILY_KEY:
        for query, kind, days in TAVILY[topic]:
            for x in tavily(query, kind, days): add(x)
        print(f"    Tavily: {len(items)} results")
    if len(items) < 4:                      # Tavily missing / thin -> GDELT headlines as backup
        for query, days in NEWS[topic]:
            for a in gdelt(query, days):
                add({"date": f'{a["seendate"][:4]}-{a["seendate"][4:6]}-{a["seendate"][6:8]}',
                     "outlet": a.get("domain", ""), "title": a.get("title", "").strip(), "snippet": "", "url": a.get("url")})
    items.sort(key=lambda x: x["date"], reverse=True)
    items = items[:35]
    extra = uk_travel_advice() if topic == "flights" else None
    lines = [f'[{i+1}] {x["date"]} | {x["outlet"]} | {x["title"]}' + (f' :: {x["snippet"]}' if x.get("snippet") else "")
             + f' | {x["url"]}' for i, x in enumerate(items)]
    if extra: lines.append(f'[{len(lines)+1}] {extra["date"]} | gov.uk | {extra["text"]} | {extra["url"]}')
    texts = {x["url"]: f'{x["title"]} {x.get("snippet", "")}' for x in items}
    if extra: texts[extra["url"]] = extra["text"]
    return "\n".join(lines), texts

# a cited source only counts if its headline/excerpt is about the topic ...
RELEVANT = {
    "security": r"riyadh|saudi|houthi", "hormuz": r"hormuz", "flights": r"riyadh|saudi|lufthansa|swiss|fcdo|travel advice",
    "carriers": r"saudi|gulf|middle east", "insurance": r"insur|war risk|political violence", "airport": r"airport",
    "peers": r"riyadh",
}
def relevant(topic, text):
    return bool(text) and re.search(RELEVANT[topic], text, re.I) is not None

# ... and the page still exists (404/410/unknown host = dead; 403/429/timeouts are usually bot blocks, so kept)
def link_alive(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/130 Safari/537.36"})
        with urllib.request.urlopen(req, timeout=15): return True
    except urllib.error.HTTPError as e: return e.code not in (404, 410)
    except urllib.error.URLError as e: return "timed out" in str(e.reason)
    except Exception: return True

# ----------------------------------------------------------------------------- questions (neutral, public)
JSON_RULE = ("Answer ONLY with one JSON object, no prose, no code fences. Use null when the material does not "
             "establish something. Dates as YYYY-MM-DD. In \"sources\" list the URLs you relied on, copied exactly "
             "from the material (at least one). Keep \"summary\" to 1-2 factual sentences with dates.")

# fixed peer list for the "peers" signal: watch & jewellery houses first, then fashion houses
PEERS = ["Cartier", "Van Cleef & Arpels", "Rolex", "Omega", "Louis Vuitton", "Dior", "Hermès", "Chanel"]
PEERS_NEEDED, PEERS_DAYS = 3, 60

QUESTIONS = {
    "security": """1) Date of the most recent missile or drone strike that hit (impacted, not only intercepted) the city of Riyadh, Saudi Arabia.
2) Date of the most recent strike that hit a commercial, business or retail district in any Saudi city.
3) Is a ceasefire or truce between Saudi Arabia and the Houthis (Ansar Allah) currently in effect (agreed by both sides)?
JSON keys: last_riyadh_strike_date, last_commercial_district_strike_date, truce_in_effect (true/false/null), summary, sources.""",
    "hormuz": """1) Latest reported daily vessel transits through the Strait of Hormuz (or a 7-day average), and the date it refers to.
2) Normal / 2025 daily transits for comparison.
3) If traffic has recovered to at least 80% of 2025 levels, the date since when; else null.
JSON keys: latest_daily_transits, latest_date, baseline_2025_daily_transits, at_or_above_80pct_since, summary, sources.""",
    "flights": """1) Is SWISS currently operating scheduled flights to Riyadh (RUH)? Since what date (if resumed)?
2) Is Lufthansa currently operating scheduled flights to Riyadh? Since what date (if resumed)?
3) Does the UK FCDO currently advise against all or all-but-essential travel to Riyadh / Saudi Arabia?
4) Does the Swiss FDFA currently advise against travel to Saudi Arabia?
JSON keys: swiss_operating (true/false/null), swiss_since, lufthansa_operating (true/false/null), lufthansa_since,
uk_advises_against_travel (true/false/null), swiss_fdfa_advises_against_travel (true/false/null), summary, sources.""",
    "carriers": """1) Is DHL Express currently charging a war-risk / "Elevated Risk" surcharge on shipments to Saudi Arabia?
2) Is any of DHL, FedEx, UPS or Aramex currently suspending any shipping service to Saudi Arabia?
3) Date of the most recent suspension of shipping or cargo services to Saudi Arabia by any of these carriers.
JSON keys: dhl_risk_surcharge_active (true/false/null), any_carrier_suspension_now (true/false/null),
last_suspension_date, summary, sources.""",
    "insurance": """Are insurers currently offering war / political-violence cover for commercial property, stock and
business interruption in Saudi Arabia (onshore premises, not ships)?
JSON keys: cover_available ("yes" / "limited" / "no" / null), summary, sources.""",
    "airport": """Has any of Riyadh King Khalid (RUH), Jeddah (JED) or Dammam (DMM) airports been fully closed to commercial
traffic for more than 7 consecutive days at any time in the last 30 days? Is any of them closed now?
JSON keys: closed_over_7_days_last_30 (true/false/null), closed_now (true/false/null), summary, sources.""",
    "peers": f"""For each of these brands: {", ".join(PEERS)}.
Is its boutique (own store or local partner store) in Riyadh, Saudi Arabia currently open to customers?
If it was closed during the recent conflict and has reopened, on what date did it reopen?
Pop-up or temporary stores do NOT count as an open boutique. General shopping guides or store directories without a
date are not evidence. Report a brand only when a dated item in the material says something about its Riyadh store;
otherwise use null.
JSON keys: brands (object: brand name -> {{"open": true/false/null, "reopened_date": "YYYY-MM-DD" or null}}),
summary, sources.""",
}

def build_prompt(topic, material, prev_facts):
    prev = json.dumps({k: v for k, v in (prev_facts or {}).items() if k != "sources"}, ensure_ascii=False)
    return (f"Today is {TODAY}. You are a careful fact-checker.\n\n"
            f"NEWS MATERIAL (date | outlet | headline :: excerpt | URL):\n{material or '(no items found)'}\n\n"
            f"FACTS FROM EARLIER CHECKS (may be outdated; keep a date unless the material shows a newer one):\n{prev}\n\n"
            f"Using ONLY the material and the earlier facts, answer:\n{QUESTIONS[topic]}\n{JSON_RULE}")

# ----------------------------------------------------------------------------- Gemini
def ask_gemini(prompt, key):
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.1}}
    if USE_SEARCH: body["tools"] = [{"google_search": {}}]
    for model in list(MODELS):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(3):
            req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "x-goog-api-key": key})
            try:
                with urllib.request.urlopen(req, timeout=150) as r:
                    res = json.load(r)
                text = "".join(p.get("text", "") for p in res["candidates"][0]["content"]["parts"])
                return parse_json(text), model
            except urllib.error.HTTPError as e:
                msg = e.read().decode(errors="replace")
                short = (json.loads(msg).get("error", {}).get("message", "") if msg.startswith("{") else msg)[:160]
                print(f"    {model}: HTTP {e.code} {short}")
                if e.code == 404 and model in MODELS: MODELS.remove(model)
                if e.code in (404, 400, 403, 429) or attempt >= 1:
                    break                                    # quota / busy / gone -> try the next model now
                time.sleep(8)                                # one short retry for 500/503 "high demand"
            except Exception as e:
                print(f"    {model}: {type(e).__name__} {e}")
                time.sleep(5)
    return None, None

def parse_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m: return None
    try: return json.loads(m.group(0))
    except json.JSONDecodeError: return None

# ----------------------------------------------------------------------------- our rules (local only)
def d(s):
    try: return dt.date.fromisoformat(str(s)[:10])
    except Exception: return None

def days_since(s):
    x = d(s); return (TODAY - x).days if x else None

def num(x):
    try: return float(str(x).replace(",", ""))
    except Exception: return None

def rule_security(a):
    ds = days_since(a.get("last_riyadh_strike_date"))
    quiet = ds is not None and ds >= 183
    truce = a.get("truce_in_effect") is True
    if ds is None and a.get("truce_in_effect") is None: return None
    return "met" if quiet and truce else "partial" if quiet or truce else "not_met"

def rule_hormuz(a):
    lt, base = num(a.get("latest_daily_transits")), num(a.get("baseline_2025_daily_transits"))
    if not lt or not base: return None
    ratio, since = lt / base, days_since(a.get("at_or_above_80pct_since"))
    if ratio >= 0.8 and since is not None and since >= 90: return "met"
    return "partial" if ratio >= 0.5 else "not_met"

def rule_flights(a):
    ops = [a.get("swiss_operating"), a.get("lufthansa_operating")]
    if all(v is None for v in ops) and a.get("uk_advises_against_travel") is None: return None
    back_3m = a.get("swiss_operating") is True and (days_since(a.get("swiss_since")) or 0) >= 90
    eased = a.get("uk_advises_against_travel") is False and a.get("swiss_fdfa_advises_against_travel") is not True
    if back_3m and eased: return "met"
    return "partial" if any(v is True for v in ops) or eased else "not_met"

def rule_carriers(a):
    s, sur = a.get("any_carrier_suspension_now"), a.get("dhl_risk_surcharge_active")
    if s is None and sur is None: return None
    last = days_since(a.get("last_suspension_date"))
    if s is False and (last is None or last >= 183) and sur is False: return "met"
    return "partial" if s is False or sur is False else "not_met"

def rule_insurance(a):
    return {"yes": "met", "limited": "partial", "no": "not_met"}.get(str(a.get("cover_available")).lower())

def rule_peers(a):
    """met: >= 3 of the 8 peers open in Riyadh for >= 60 days; partial: 1-2; not_met: none open and some closed."""
    b = a.get("brands") or {}
    known = [v for v in b.values() if isinstance(v, dict) and v.get("open") is not None]
    if not known: return None                       # nothing in the news -> stays "unknown"
    ok = [v for v in known if v["open"] is True
          and (v.get("reopened_date") is None or (days_since(v["reopened_date"]) or 0) >= PEERS_DAYS)]
    back = [v for v in known if v["open"] is True]
    if len(ok) >= PEERS_NEEDED: return "met"
    if back: return "partial"
    return "not_met"

SIGNAL_RULES = {"security": rule_security, "hormuz": rule_hormuz, "flights": rule_flights,
                "carriers": rule_carriers, "insurance": rule_insurance, "peers": rule_peers}

def flag_commercial(f):
    a = f.get("security")
    if a is None: return None
    ds = days_since(a.get("last_commercial_district_strike_date"))
    return "active" if ds is not None and ds <= 30 else "clear"

def flag_airport(f):
    a = f.get("airport")
    if a is None or (a.get("closed_over_7_days_last_30") is None and a.get("closed_now") is None): return None
    return "active" if a.get("closed_over_7_days_last_30") is True else "clear"

def flag_carriers(f):
    a = f.get("carriers")
    if a is None or a.get("any_carrier_suspension_now") is None: return None
    return "active" if a.get("any_carrier_suspension_now") is True else "clear"

FLAG_RULES = [("commercial district", flag_commercial, "security"), ("Airport", flag_airport, "airport"),
              ("Carriers suspend", flag_carriers, "carriers")]

def merge(old, new):
    """Keep remembered facts: for last_*_date take the later date; otherwise new value unless null."""
    out = dict(old or {})
    for k, v in new.items():
        if k == "brands" and isinstance(v, dict):          # per brand: keep what we knew unless the news says more
            prev = dict(out.get("brands") or {})
            for name, info in v.items():
                if isinstance(info, dict) and info.get("open") is not None:
                    prev[name] = {**(prev.get(name) or {}), **{x: y for x, y in info.items() if y is not None}}
            out["brands"] = prev
        elif k.startswith("last_") and k.endswith("_date"):
            a, b = d(out.get(k)), d(v)
            out[k] = max([x for x in (a, b) if x], default=None)
            out[k] = out[k].isoformat() if out[k] else None
        elif v is not None:
            out[k] = v
    return out

# ----------------------------------------------------------------------------- main
def main():
    mock = json.load(open(sys.argv[sys.argv.index("--mock") + 1])) if "--mock" in sys.argv else None
    key = os.environ.get("GEMINI_API_KEY", "")
    if not mock and not key: sys.exit("GEMINI_API_KEY is not set")

    data = json.load(open(DATA, encoding="utf-8"))
    facts = data.get("facts", {})
    answered, used_model = {}, None
    only = [t.strip() for t in os.environ.get("ONLY_TOPICS", "").split(",") if t.strip()]
    for topic in (only or QUESTIONS):
        print(f"- {topic}")
        if mock:
            a, allowed = mock.get(topic), None
        else:
            material, texts = collect(topic)
            print(f"    {len(texts)} news items")
            allowed = {u for u, t in texts.items() if relevant(topic, t)}
            a, m = ask_gemini(build_prompt(topic, material, facts.get(topic)), key)
            used_model = m or used_model
        if not isinstance(a, dict):
            print("    no usable answer; keeping previous statuses"); continue
        srcs = [u for u in (a.get("sources") or []) if str(u).startswith("http") and (allowed is None or u in allowed)]
        if allowed is not None:
            dead = [u for u in srcs if not link_alive(u)]
            if dead: print(f"    dropped dead links: {dead}")
            srcs = [u for u in srcs if u not in dead]
        if not srcs:
            print("    answer cited no source from the material; keeping previous statuses"); continue
        a["sources"] = srcs
        facts[topic] = merge(facts.get(topic), a)
        facts[topic]["checked"] = TODAY.isoformat()
        answered[topic] = facts[topic]
        print(f"    ok: {a.get('summary', '')[:140]}")

    changed = []
    for s in data["signals"]:
        rule, a = SIGNAL_RULES.get(s["id"]), answered.get(s["id"])
        if not rule or not a: continue
        new = rule(a)
        if new is None:                       # answered but inconclusive: keep the status, show what was checked
            s["evidence"] = f'Checked {TODAY:%d %b %Y}: {a.get("summary") or "no conclusive news"}'
            s["source"] = ""
            continue
        if new != s["status"]: changed.append(f'{s["id"]}: {s["status"]} -> {new}')
        s["status"], s["evidence"], s["source"] = new, a.get("summary") or s["evidence"], a["sources"][0]
    for f in data["redflags"]:
        for needle, rule, qk in FLAG_RULES:
            if needle.lower() in f["name"].lower():
                if qk not in answered: break
                new = rule(answered)
                if new is None: break
                a = answered[qk]
                if new != f["status"]: changed.append(f'{f["name"]}: {f["status"]} -> {new}')
                f["status"], f["evidence"], f["source"] = new, a.get("summary") or f["evidence"], a["sources"][0]
                break

    if answered: data["checked"] = TODAY.isoformat()
    data["facts"] = facts
    data["updated_by"] = f"auto ({used_model or 'mock'}): {len(answered)}/{len(only or QUESTIONS)} topics answered" + (f" ({', '.join(only)} only)" if only else "")
    json.dump(data, open(DATA, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("changes:", changed or "none")
    if not answered: sys.exit("no topic could be answered (key, quota or model problem); statuses kept")

if __name__ == "__main__":
    main()
