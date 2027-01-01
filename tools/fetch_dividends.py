#!/usr/bin/env python3
"""Fill data/egx/dividends.json from the EGX dividend filings mirrored on 6ix.

The exchange's own site sits behind a JavaScript challenge, so a plain HTTP client never sees the
disclosure list. 6ix republishes each EGX filing with the same facts in a fixed block:

    Release Company Name : Sidi Kerir Petrochemicals
    ISIN Code: EGS380S1C017
    Reuters Code: SKPC.CA
    Type of Dividend : Cash
    Coupon No. : 22
    Dividend per Share : EGP 0.500
    Payment Date : 31/12/2026
    Dividend Date : 28/12/2026

Those lines are parsed back into the shape the app already reads: ticker -> list of coupons with
coupon, currency, coupon_no, last_cum_date, payout_start, type, source_url, disclosed_at, title.

Existing rows are never dropped: a coupon already in the file keeps its place, and a new one is
added next to it. Rows are deduped on (coupon_no, last_cum_date, payout_start).

Usage: python3 tools/fetch_dividends.py [--months 3] [--dry-run]
"""
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, 'data', 'egx', 'dividends.json')
SITEMAPS = [
    'https://6ix.com/sitemap-news-a-recent-30d-01.xml',
    'https://6ix.com/sitemap-news-a-recent-30d-02.xml',
]
STOCKS_SITEMAP = 'https://6ix.com/sitemap-stocks-intl-1.xml'
# the news sitemaps only hold 30 days, so a filing that fell out of them is still reachable at a
# stable address built from the company slug and the Reuters code. Probe the names whose newest
# coupon is old, and cap the extra requests so one run cannot turn into a crawl.
PROBE_AFTER_DAYS = 100
PROBE_LIMIT = 120
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
# an EGX filing slug always carries the Reuters code: ...-skpcca-declares-cash-dividends
EGX_DIV = re.compile(r'-([a-z0-9]{2,6})ca-declares[a-z0-9\-]*dividend', re.I)


def get(url, tries=3, timeout=45):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode('utf-8', 'ignore')
        except Exception as e:          # a mirror that throttles is not a reason to lose the run
            last = e
            time.sleep(2 + i * 3)
    raise SystemExit('fetch failed: %s (%s)' % (url, last))


def try_get(url, timeout=25):
    """One attempt, no retries: a probe that misses is normal, not a failed run."""
    try:
        req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode('utf-8', 'ignore')
    except Exception:
        return None


def egx_slugs():
    """ticker -> 6ix company slug, read from the stock sitemap (.../stock/egx-<tk>/<slug>)."""
    x = try_get(STOCKS_SITEMAP, timeout=60)
    if not x:
        print('stock sitemap unavailable')
        return {}
    out = {}
    for u in re.findall(r'<loc>([^<]+)</loc>', x):
        m = re.search(r'/stock/egx-([a-z0-9]+)/([a-z0-9\-]+)$', u, re.I)
        if m:
            out[m.group(1).upper()] = m.group(2)
    return out


def strip_html(h):
    h = re.sub(r'<script[\s\S]*?</script>', ' ', h)
    h = re.sub(r'<style[\s\S]*?</style>', ' ', h)
    h = re.sub(r'<[^>]+>', ' ', h)
    return re.sub(r'\s+', ' ', h.replace('&nbsp;', ' ').replace('&amp;', '&'))


LABELS = ['Release Company Name', 'ISIN Code', 'Reuters Code', 'Type of Dividend', 'Coupon No.',
          'Dividend per Share', 'Payment Date', 'Dividend Date', 'The Release in Arabic',
          'The Release in English', 'News Attachment']


def field(txt, label):
    """The value of one label in the filing block: everything up to the next known label."""
    m = re.search(re.escape(label) + r'\s*:?\s*', txt)
    if not m:
        return ''
    rest = txt[m.end():]
    cut = len(rest)
    for lb in LABELS:
        if lb == label:
            continue
        i = rest.find(lb)
        if 0 <= i < cut:
            cut = i
    return rest[:cut].strip()


def iso_date(s):
    m = re.search(r'(\d{1,2})/(\d{1,2})/(\d{4})', s or '')
    if not m:
        return ''
    d, mo, y = m.group(1), m.group(2), m.group(3)
    return '%s-%02d-%02d' % (y, int(mo), int(d))


def parse_article(url, html):
    txt = strip_html(html)
    if 'Dividend per Share' not in txt:
        return None
    mcode = re.search(r'Reuters Code\s*:\s*([A-Z0-9]+)\.CA', txt)
    if not mcode:
        return None
    tk = mcode.group(1).upper()
    typ = 'cash' if re.search(r'Type of Dividend\s*:\s*Cash', txt, re.I) else 'stock'
    cno = field(txt, 'Coupon No.')
    cno = re.sub(r'[^0-9]', '', cno) or None
    per = field(txt, 'Dividend per Share')
    cur = 'EGP'
    mc = re.search(r'([A-Z]{3})\s*([\d.,]+)', per or '')
    amount = None
    if mc:
        cur = mc.group(1)
        try:
            amount = float(mc.group(2).replace(',', ''))
        except ValueError:
            amount = None
    pay = iso_date(field(txt, 'Payment Date'))
    cum = iso_date(field(txt, 'Dividend Date'))
    title_m = re.search(r'<title>([^<]{10,200})</title>', html)
    title = (title_m.group(1).split('|')[0].strip() if title_m else '')
    disc = ''
    md = re.search(r'Filed with EGX\s*·\s*([A-Z][a-z]{2} \d{1,2}, \d{4})', txt)
    if md:
        try:
            disc = time.strftime('%Y-%m-%d', time.strptime(md.group(1), '%b %d, %Y'))
        except Exception:
            disc = ''
    return {
        'ticker': tk,
        'year': int((cum or pay or disc or '2026')[:4]),
        'coupon': amount,
        'currency': cur,
        'coupon_no': cno,
        'last_cum_date': cum or None,
        'payout_start': pay or None,
        'type': typ,
        'fiscal_year': None,
        'source_url': url,
        'disclosed_at': disc or None,
        'title': title,
    }


def main():
    dry = '--dry-run' in sys.argv
    try:
        data = json.load(open(OUT, encoding='utf-8'))
    except Exception:
        data = {}
    have = set()
    for tk, rows in data.items():
        for r in rows or []:
            have.add((tk, str(r.get('coupon_no')), r.get('last_cum_date'), r.get('payout_start')))

    urls = []
    for sm in SITEMAPS:
        try:
            x = get(sm)
        except SystemExit as e:
            print('skip sitemap:', e)
            continue
        for u in re.findall(r'<loc>([^<]+)</loc>', x):
            if EGX_DIV.search(u) and u not in urls:
                urls.append(u)
    print('candidate filings:', len(urls))

    added = 0
    for u in urls:
        try:
            html = get(u, tries=2)
        except SystemExit:
            print('  skip', u)
            continue
        row = parse_article(u, html)
        if not row:
            continue
        key = (row['ticker'], str(row['coupon_no']), row['last_cum_date'], row['payout_start'])
        if key in have:
            continue
        have.add(key)
        data.setdefault(row['ticker'], []).insert(0, {k: v for k, v in row.items() if k != 'ticker'})
        added += 1
        print('  + %s %s %s cum=%s pay=%s' % (row['ticker'], row['type'], row['coupon'], row['last_cum_date'], row['payout_start']))

    # the same filing, a second way in: names whose newest coupon is older than the sitemap
    # window (or absent) get one probe at their stable article address
    slugs = egx_slugs()
    today = time.strftime('%Y-%m-%d')
    stale = []
    for tk in sorted(slugs):
        rows = data.get(tk) or []
        dates = [r.get('last_cum_date') or r.get('payout_start') or '' for r in rows]
        newest = max([d for d in dates if d] or [''])
        if newest:
            try:
                age = (time.mktime(time.strptime(today, '%Y-%m-%d')) - time.mktime(time.strptime(newest, '%Y-%m-%d'))) / 86400
            except Exception:
                age = 999
            if age < PROBE_AFTER_DAYS:
                continue
        stale.append((newest, tk, slugs[tk]))
    # most recently active first: a name that declared in the spring and nothing since is the one
    # most likely to have a filing the sitemaps missed
    stale.sort(key=lambda x: x[0], reverse=True)
    print('probe candidates:', len(stale), 'of', len(slugs))
    for _newest, tk, slug in stale[:PROBE_LIMIT]:
        u = 'https://6ix.com/news/%s-%sca-declares-cash-dividends' % (slug, tk.lower())
        html = try_get(u)
        if not html:
            continue
        row = parse_article(u, html)
        if not row:
            continue
        key = (row['ticker'], str(row['coupon_no']), row['last_cum_date'], row['payout_start'])
        if key in have:
            continue
        have.add(key)
        data.setdefault(row['ticker'], []).insert(0, {k: v for k, v in row.items() if k != 'ticker'})
        added += 1
        print('  + %s %s %s cum=%s pay=%s (probe)' % (row['ticker'], row['type'], row['coupon'], row['last_cum_date'], row['payout_start']))

    for tk in data:
        data[tk].sort(key=lambda r: (r.get('last_cum_date') or '', r.get('payout_start') or ''), reverse=True)

    print('new rows:', added)
    if dry or not added:
        return
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('wrote', OUT)


if __name__ == '__main__':
    main()
