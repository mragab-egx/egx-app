#!/usr/bin/env python3
"""Merge EGX dividend filings read from foudalens' per-filing page into data/egx/dividends.json.

foudalens renders the filing's own block as text under «Smart disclosure summary», so nothing has
to be read from the scanned PDF:

    Dividend per Share : EGP 0.1136524318
    Payment Date : 30/12/2026
    Dividend Date : 27/12/2026
    Ex-Dividend Date : 28/12/2026
    Type of Dividend : Cash
    Coupon No. : 20

Mapping to the app's rows follows tools/fetch_dividends.py, which reads the same block from 6ix:
Dividend Date -> last_cum_date, Payment Date -> payout_start. The ex-date is kept as ex_date for
reference and is not used for ordering.

Add-only: a filing already in the file (same EGX NewsID) is skipped, everything else is untouched.

Input: a JSON file holding a list of
  {"ticker": "EFIH", "news_id": "299453", "published": "2026-12-15", "summary": "<page text>"}

Usage:
  python3 tools/merge_dividends_dom.py --in /tmp/div_scans.json [--dry-run]
"""
import json, re, sys

DIV_PATH = 'data/egx/dividends.json'
EGX_URL = 'https://www.egx.com.eg/en/NewsDetails.aspx?NewsID=%s'


def grab(text, pattern):
    """One labelled value out of the summary block. The block is sometimes one long line, so each
    pattern stops at the value itself instead of running to the next colon."""
    m = re.search(pattern, text, re.I)
    return m.group(1).strip() if m else None


def dmy(v):
    """30/12/2026 -> 2026-12-30. Anything else stays as printed rather than being guessed."""
    if not v:
        return None
    m = re.match(r'^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$', v)
    if not m:
        return None
    d, mo, y = m.groups()
    return '%s-%02d-%02d' % (y, int(mo), int(d))


def parse(item):
    s = item.get('summary') or ''
    coupon_txt = grab(s, r'Dividend per Share\s*:\s*(?:EGP|USD)?\s*([0-9]+(?:\.[0-9]+)?)')
    if not coupon_txt:
        return None
    cur = 'USD' if re.search(r'Dividend per Share\s*:\s*USD', s, re.I) else 'EGP'
    typ = (grab(s, r'Type of Dividend\s*:\s*([A-Za-z]+)') or 'cash').lower()
    return {
        'year': int(str(item.get('published') or '')[:4]) if str(item.get('published') or '')[:4].isdigit() else None,
        'coupon': float(coupon_txt),
        'currency': cur,
        'coupon_no': grab(s, r'Coupon No\.?\s*:\s*([0-9]+)'),
        'last_cum_date': dmy(grab(s, r'(?<!Ex-)Dividend Date\s*:\s*([0-9]{1,2}/[0-9]{1,2}/[0-9]{4})')),
        'payout_start': dmy(grab(s, r'Payment Date\s*:\s*([0-9]{1,2}/[0-9]{1,2}/[0-9]{4})')),
        'ex_date': dmy(grab(s, r'Ex-Dividend Date\s*:\s*([0-9]{1,2}/[0-9]{1,2}/[0-9]{4})')),
        'type': 'stock' if 'stock' in typ else 'cash',
        'fiscal_year': None,
        'source_url': EGX_URL % item['news_id'],
        'disclosed_at': item.get('published'),
        'title': 'Cash dividends per the EGX filing (read from foudalens)',
    }


def main():
    args = sys.argv[1:]
    src = args[args.index('--in') + 1] if '--in' in args else '/tmp/div_scans.json'
    dry = '--dry-run' in args
    with open(src, encoding='utf-8') as f:
        items = json.load(f)
    with open(DIV_PATH, encoding='utf-8') as f:
        data = json.load(f)
    before = sum(len(v) for v in data.values() if isinstance(v, list))
    have = set()
    for rows in data.values():
        for r in rows or []:
            m = re.search(r'NewsID=(\d+)', str(r.get('source_url') or ''))
            if m:
                have.add(m.group(1))
    added, skipped, failed = [], [], []
    for it in items:
        if str(it.get('news_id')) in have:
            skipped.append(it)
            continue
        row = parse(it)
        if not row:
            failed.append(it)
            continue
        data.setdefault(it['ticker'].upper(), []).insert(0, row)
        have.add(str(it['news_id']))
        added.append((it['ticker'].upper(), row))
    after = sum(len(v) for v in data.values() if isinstance(v, list))
    print('rows before %d, after %d' % (before, after))
    for tk, r in added:
        print('  + %s coupon %s no %s cum %s pay %s ex %s (%s)' %
              (tk, r['coupon'], r['coupon_no'], r['last_cum_date'], r['payout_start'], r['ex_date'], r['currency']))
    for it in skipped:
        print('  = %s NewsID %s already held' % (it.get('ticker'), it.get('news_id')))
    for it in failed:
        print('  ! %s NewsID %s had no dividend block' % (it.get('ticker'), it.get('news_id')))
    if dry:
        print('dry run: nothing written')
        return
    if added:
        with open(DIV_PATH, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print('written', DIV_PATH)


if __name__ == '__main__':
    main()
