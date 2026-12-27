# Fetches the news feeds for the two home tabs and writes data/news.json.
# RSS/Atom only, no keys. Feeds were live-tested by the user's agent on 2026-12-26.
import json, re, time, urllib.request, urllib.parse, datetime as dt, html

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
EG = [
    ("amwalalghad.com", "https://www.amwalalghad.com/feed/"),
    ("hapijournal.com", "https://hapijournal.com/category/%D8%B3%D9%88%D9%82-%D9%85%D8%A7%D9%84/feed/"),
    ("alborsaanews.com", "https://alborsaanews.com/feed"),
    ("enterpriseam.com", "https://enterpriseam.com/egypt/feed/"),
    ("Google News", "https://news.google.com/rss/search?q=%D8%A7%D9%84%D8%A8%D9%88%D8%B1%D8%B5%D8%A9%20%D8%A7%D9%84%D9%85%D8%B5%D8%B1%D9%8A%D8%A9&hl=ar&gl=EG&ceid=EG:ar"),
]
GL = [
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("CNBC", "https://www.cnbc.com/id/100727362/device/rss/rss.html"),
    ("Investing.com", "https://www.investing.com/rss/news_11.rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
]

def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "ignore")

def strip(x):
    return html.unescape(re.sub(r"<[^>]+>", "", x or "")).strip()

def parse(xml, source):
    out = []
    for block in re.findall(r"<item[\s>].*?</item>", xml, re.S) + re.findall(r"<entry[\s>].*?</entry>", xml, re.S):
        def tag(name):
            m = re.search(r"<%s[^>]*>(.*?)</%s>" % (name, name), block, re.S)
            return strip(m.group(1)) if m else ""
        title = tag("title")
        if not title:
            continue
        link = tag("link")
        if not link:
            m = re.search(r'<link[^>]*href="([^"]+)"', block)
            link = m.group(1) if m else ""
        date = tag("pubDate") or tag("published") or tag("updated")
        ts = None
        for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
            try:
                ts = dt.datetime.strptime(date.strip(), fmt)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=dt.timezone.utc)
                break
            except Exception:
                continue
        out.append({"title": title, "url": link, "source": source,
                    "ts": int(ts.timestamp()) if ts else None})
    return out


# ---------- article body + images ----------
# The reader inside the app shows the article text and its pictures. We extract them here,
# at build time, because a browser cannot fetch another site's page directly.
def _abs(u, base):
    try:
        return urllib.parse.urljoin(base, u)
    except Exception:
        return u

def extract_article(url):
    """Return (paragraphs, images). Never raises; empty lists mean the page would not give it up."""
    try:
        page = fetch(url)
    except Exception as e:
        print("body fail", str(e)[:50])
        return [], []
    if not page or len(page) < 500:
        return [], []
    images = []
    m = re.search(r'<meta[^>]+(?:property|name)=["\']og:image["\'][^>]+content=["\']([^"\']+)', page, re.I)
    if m:
        images.append(_abs(m.group(1), url))
    clean = re.sub(r'(?is)<(script|style|noscript|svg|iframe|form)[^>]*>.*?</\1>', ' ', page)
    seg = clean
    for pat in (r'(?is)<article[^>]*>(.*?)</article>', r'(?is)<div[^>]+class=["\'][^"\']*(?:entry-content|post-content|article-body|story-body)[^"\']*["\'][^>]*>(.*?)</div>'):
        mm = re.search(pat, clean)
        if mm and len(mm.group(1)) > 800:
            seg = mm.group(1)
            break
    paras, seen = [], set()
    for raw in re.findall(r'(?is)<p[^>]*>(.*?)</p>', seg):
        t = re.sub(r'\s+', ' ', strip(raw)).strip()
        if len(t) < 60 or t in seen:
            continue
        seen.add(t)
        paras.append(t)
        if len(paras) >= 30 or sum(len(x) for x in paras) > 12000:
            break
    if len(images) < 3:
        for src in re.findall(r'(?is)<img[^>]+(?:data-src|src)=["\']([^"\']+)', seg):
            if re.search(r'\.(jpe?g|png|webp)', src, re.I) and 'logo' not in src.lower():
                u = _abs(src, url)
                if u not in images:
                    images.append(u)
            if len(images) >= 3:
                break
    return paras, images[:3]

def build(feeds, cap=40):
    seen, items = set(), []
    for source, url in feeds:
        try:
            got = parse(fetch(url), source)
            print(source, len(got))
            items.extend(got)
        except Exception as e:
            print("fail", source, str(e)[:60])
    # dedupe by normalised title, newest first, with a per-source cap so one feed cannot crowd the tab
    out, per = [], {}
    for it in sorted(items, key=lambda x: x.get("ts") or 0, reverse=True):
        key = re.sub(r"[^\w\u0600-\u06FF]+", " ", it["title"].lower()).strip()[:80]
        if key in seen:
            continue
        if per.get(it["source"], 0) >= 12:
            continue
        seen.add(key)
        per[it["source"]] = per.get(it["source"], 0) + 1
        out.append(it)
        if len(out) >= cap:
            break
    return out

# ---------- Arabic for the global tab ----------
# Free, keyless machine translation at build time (Google public endpoint, MyMemory as fallback).
# Translations are cached, so the nightly run only translates what is new. An item with no
# translation gets title_ar = None and the app drops it from the Arabic view: no half-English cards.
SRC_AR = {"CNBC": "سي إن بي سي", "Investing.com": "إنفستنج.كوم", "Al Jazeera": "الجزيرة",
          "Google News": "جوجل نيوز", "amwalalghad.com": "أموال الغد", "hapijournal.com": "حابي",
          "alborsaanews.com": "البورصة", "enterpriseam.com": "إنتربرايز"}
CACHE = "data/news_ar_cache.json"
try:
    cache = json.load(open(CACHE, encoding="utf-8"))
except Exception:
    cache = {}

def _get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "ignore")

def translate(text):
    q = urllib.parse.quote(text[:900])
    try:
        j = json.loads(_get("https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=ar&dt=t&q=" + q))
        out = "".join(seg[0] for seg in j[0] if seg and seg[0])
        if out.strip():
            return out.strip()
    except Exception as e:
        print("gtx fail", str(e)[:50])
    try:
        j = json.loads(_get("https://api.mymemory.translated.net/get?q=" + q + "&langpair=en|ar"))
        out = (j.get("responseData") or {}).get("translatedText") or ""
        if out.strip() and "MYMEMORY WARNING" not in out:
            return out.strip()
    except Exception as e:
        print("mymemory fail", str(e)[:50])
    return None

def eg_source(it):
    s = it.get("source") or ""
    if s == "Google News":
        m = re.match(r"^(.*)\s-\s([^-]{3,60})$", it.get("title") or "")
        if m:
            return m.group(2).strip()
    return SRC_AR.get(s, s)

def arabise(items, global_tab):
    for it in items:
        title = it.get("title") or ""
        if global_tab and re.search(r"[A-Za-z]", title):
            tr = cache.get(title)
            if not tr:
                tr = translate(title)
                if tr:
                    cache[title] = tr
                time.sleep(0.15)
            it["title_ar"] = tr
        else:
            it["title_ar"] = title          # Egyptian feeds are already Arabic
        it["source_ar"] = (SRC_AR.get(it.get("source") or "", it.get("source") or "")
                           if global_tab else eg_source(it))
    return items

eg = build(EG)
for it in eg[:32]:
    if it.get("source") == "Google News":
        continue          # google news links need a redirect hop we do not resolve
    paras, imgs = extract_article(it.get("url") or "")
    if paras:
        it["body"] = paras
    if imgs:
        it["image"] = imgs[0]
    if len(imgs) > 1:
        it["images"] = imgs
    print("body", len(paras), "img", len(imgs), (it.get("title") or "")[:40])
eg = arabise(eg, False)
gl = arabise(build(GL), True)
if len(cache) > 1500:
    cache = dict(list(cache.items())[-1500:])
json.dump(cache, open(CACHE, "w"), ensure_ascii=False, separators=(",", ":"))
data = {"updated": int(dt.datetime.now(dt.timezone.utc).timestamp()), "eg": eg, "global": gl}
json.dump(data, open("data/news.json", "w"), ensure_ascii=False, separators=(",", ":"))
missing = sum(1 for x in gl if not x.get("title_ar"))
print("eg", len(eg), "global", len(gl), "untranslated", missing)
