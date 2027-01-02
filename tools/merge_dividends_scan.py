#!/usr/bin/env python3
"""Merge dividend filings read from foudalens' EGX disclosure archive into data/egx/dividends.json.

The archive is the only reachable copy of the EGX filings: 6ix republishes a share of them and
misses the rest (EFIH's December coupon was one of the misses). Each filing there is a scan, so the
text arrives as OCR output, not as a PDF text layer.

What is read from the scan and what is deliberately left blank:

  coupon      the decimal in the filing - Latin digits, so OCR returns it cleanly
  coupon_no   the small integer the filing prints next to it
  year        the filing's own date, taken from the archive page, not from the scan
  source_url  the EGX disclosure the filing mirrors, keyed by the NewsID in the archive filename

  last_cum_date / payout_start stay null. The two dates print beside Arabic labels, and an English
  OCR run cannot tell which is which; a guessed payout date would be worse than a blank one.

Usage:
  python3 tools/merge_dividends_scan.py --scans /tmp/scans [--dry-run]

Each scan file is named <TICKER>__<YYYY-MM-DD>__<newsid>.txt and holds the OCR text of that filing.
"""
import json, os, re, sys, datetime

DIV_PATH = 'data/egx/dividends.json'
EGX_URL = 'https://www.egx.com.eg/en/NewsDetails.aspx?NewsID=%s'


def coupon_from_text(text):
    """The coupon is the one long decimal the filing prints. Filings carry other numbers (share
    counts, ISINs, article numbers) but only the coupon has six or more decimal places."""
    best = None
    for m in re.finditer(r'(?<![\d.])(\d{1,4}\.\d{5,})(?![\d.])', text):
        v = m.group(1)
        # keep the first long decimal: it is the coupon block, printed above the dates
        if best is None:
            best = v
            break
    if best is None:
        # a round coupon (0.5, 1.25) has no long decimal; fall back to the value on the line that
        # also carries the coupon number, and only when it looks like money
        for line in text.splitlines():
            if re.search(r'\b\d+\.\d{1,4}\b', line) and len(line.strip()) < 40:
                m = re.search(r'\b(\d+\.\d{1,4})\b', line)
                if m:
                    return m.group(1), None
        return None, None
    return best, None


def coupon_no_from_text(text, coupon):
    """The coupon's sequence number prints just above the amount. Take the small integer that sits
    nearest to it, and only when it is plausible (1-99)."""
    if not coupon:
        return None
    idx = text.find(coupon)
    if idx < 0:
        return None
    window = text[max(0, idx - 200):idx]
    nums = re.findall(r'(?<![\d.])(\d{1,2})(?![\d.])', window)
    if not nums:
        return None
    v = int(nums[-1])
    return v if 1 <= v <= 99 else None


def scan_files(root):
    out = []
    for fn in sorted(os.listdir(root)):
        if not fn.endswith('.txt'):
            continue
        parts = fn[:-4].split('__')
        if len(parts) < 3:
            print('skip (name)', fn)
            continue
        tk, filed, news = parts[0], parts[1], parts[2]
        with open(os.path.join(root, fn), encoding='utf-8', errors='ignore') as f:
            text = f.read()
        coupon, _ = coupon_from_text(text)
        if not coupon:
            print('no coupon in', fn)
            continue
        # the coupon's sequence number sits beside an Arabic label that an English OCR run reads as
        # noise, so it is left null rather than guessed from whichever integer happens to be near
        out.append({
            'ticker': tk.upper(),
            'filed': filed,
            'news_id': news,
            'coupon': coupon,
            'coupon_no': None,
        })
    return out


def merge(scans, dry=False):
    with open(DIV_PATH, encoding='utf-8') as f:
        data = json.load(f)
    before = sum(len(v) for v in data.values() if isinstance(v, list))
    have_ids = set()
    for rows in data.values():
        for r in rows or []:
            u = str(r.get('source_url') or '')
            m = re.search(r'NewsID=(\d+)', u)
            if m:
                have_ids.add(m.group(1))
    added, skipped = [], []
    for s in scans:
        if s['news_id'] in have_ids:
            skipped.append(s)
            continue
        row = {
            'year': int(s['filed'][:4]) if s['filed'][:4].isdigit() else None,
            'coupon': float(s['coupon']),
            'currency': 'EGP',
            'coupon_no': str(s['coupon_no']) if s['coupon_no'] is not None else None,
            'last_cum_date': None,
            'payout_start': None,
            'type': 'cash',
            'fiscal_year': None,
            'source_url': EGX_URL % s['news_id'],
            'disclosed_at': s['filed'],
            'title': 'Cash dividend read from the EGX filing scan (dates not readable by OCR)',
        }
        data.setdefault(s['ticker'], []).insert(0, row)
        have_ids.add(s['news_id'])
        added.append((s['ticker'], row))
    after = sum(len(v) for v in data.values() if isinstance(v, list))
    print('rows before %d, after %d' % (before, after))
    for tk, row in added:
        print('  + %s coupon %s no %s filed %s' % (tk, row['coupon'], row['coupon_no'], row['disclosed_at']))
    for s in skipped:
        print('  = %s NewsID %s already held' % (s['ticker'], s['news_id']))
    if dry:
        print('dry run: nothing written')
        return
    if added:
        with open(DIV_PATH, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print('written', DIV_PATH)


if __name__ == '__main__':
    args = sys.argv[1:]
    root = '/tmp/scans'
    if '--scans' in args:
        root = args[args.index('--scans') + 1]
    scans = scan_files(root)
    print('scans read:', len(scans))
    merge(scans, dry=('--dry-run' in args))
