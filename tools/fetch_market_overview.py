"""Fetch official EGX Market Overview & Investor Activity from open EGX daily close reports.

Primary source: Hapi Journal daily EGX close report (published after every EGX trading
session via open RSS `https://hapijournal.com/category/سوق-مال/feed/` and cached in
`data/news.json`), which reports exact official EGX numbers:
- Official session turnover (EGP) & executed trades count
- Investor net buy/sell by nationality (Egyptians / Arabs / Foreigners)
  broken down into Total, Individuals (الأفراد), and Institutions (المؤسسات).

Merges cleanly into `data/egx/overview.json` and `data/meta.json` (`market_liquidity`).
Never fabricates or estimates missing numbers.
"""
import datetime as dt
import html as html_lib
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

TZ = dt.timezone(dt.timedelta(hours=2))

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'
HAPI_RSS = 'https://hapijournal.com/category/%D8%B3%D9%88%D9%82-%D9%85%D8%A7%D9%84/feed/'


def ar_digits(s):
    return str(s).translate(str.maketrans('٠١٢٣٤٥٦٧٨٩٫٬', '0123456789.,'))


def parse_egp_amount(num_str, unit_str=''):
    s = ar_digits(num_str).replace(',', '').strip()
    try:
        v = float(s)
    except ValueError:
        return None
    u = (unit_str or '').strip()
    if 'مليار' in u:
        return round(v * 1e9, 2)
    if 'مليون' in u:
        return round(v * 1e6, 2)
    if 'ألف' in u or 'الف' in u:
        return round(v * 1e3, 2)
    return round(v, 2)


def parse_count(num_str, unit_str=''):
    v = parse_egp_amount(num_str, unit_str)
    return int(round(v)) if v is not None else None


def clean_html_paragraphs(raw_html):
    text = re.sub(r'</p\s*>|<br\s*/?>', '\n', raw_html or '', flags=re.I)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html_lib.unescape(text)
    lines = [re.sub(r'\s+', ' ', ln).strip() for ln in text.splitlines()]
    return [ln for ln in lines if ln]


def parse_investor_paragraph(para):
    """Parse one Hapi Journal nationality paragraph into (nat, total_net, indiv_net, inst_net)."""
    p = ar_digits(para)
    nat = None
    if 'الأجانب' in p or 'الاجانب' in p:
        nat = 'foreigners'
    elif 'العرب' in p:
        nat = 'arabs'
    elif 'المصريين' in p or 'المصريون' in p:
        nat = 'egyptians'
    if not nat:
        return None

    # The total net is the first amount anywhere in the paragraph: the first comma often
    # splits «تعاملات المستثمرين العرب» from «وسجلوا صافي بقيمة 84.486 مليون جنيه», so
    # searching only the first clause used to drop the whole day.
    amt_pat = re.compile(r'([\d.,]+)\s*(مليار|مليون|ألف|الف)?\s*جنيه')
    m_tot = amt_pat.search(p)
    if not m_tot:
        return None
    head = p[:m_tot.start()]
    is_sell_head = any(k in head for k in ('البيعي', 'صافي بيع', 'نحو البيع', 'للبيع', 'مبيعات'))
    is_buy_head = any(k in head for k in ('الشرائي', 'صافي شراء', 'نحو الشراء', 'للشراء', 'مشتريات'))
    if not (is_sell_head or is_buy_head):
        return None
    head_sign = -1 if is_sell_head and not is_buy_head else 1
    if is_sell_head and is_buy_head:
        # Whichever appears first before the amount governs total net
        s_pos = min((head.find(k) for k in ('البيعي', 'صافي بيع', 'نحو البيع', 'للبيع') if k in head), default=9999)
        b_pos = min((head.find(k) for k in ('الشرائي', 'صافي شراء', 'نحو الشراء', 'للشراء') if k in head), default=9999)
        head_sign = -1 if s_pos < b_pos else 1
    tot_val = parse_egp_amount(m_tot.group(1), m_tot.group(2) or '')
    if tot_val is None:
        return None
    tot_net = round(head_sign * tot_val, 2)

    indiv_net = None
    inst_net = None

    # Scan remaining clauses after the total amount for الأفراد and المؤسسات
    rest_text = p[m_tot.end():]
    sub_clauses = re.split(r'[،,]', rest_text)
    for cl in sub_clauses:
        cl = cl.strip()
        if not cl:
            continue
        has_indiv = ('الأفراد' in cl or 'الافراد' in cl or 'للأفراد' in cl or 'للافراد' in cl)
        has_inst = ('المؤسسات' in cl or 'للمؤسسات' in cl)
        if not (has_indiv or has_inst):
            continue
        m = amt_pat.search(cl)
        if not m:
            continue
        val = parse_egp_amount(m.group(1), m.group(2) or '')
        if val is None:
            continue
        # Check explicit buy/sell cue inside this clause; otherwise inherit head_sign
        cl_sell = any(k in cl for k in ('صافي بيع', 'بيع', 'بضغط', 'بدفع من المؤسسات', 'مبيعات'))
        cl_buy = any(k in cl for k in ('صافي شراء', 'شراء', 'بدعم', 'مشتريات'))
        if cl_sell and not cl_buy:
            sign = -1
        elif cl_buy and not cl_sell:
            sign = 1
        else:
            sign = head_sign
        signed = round(sign * val, 2)
        if has_indiv and indiv_net is None:
            indiv_net = signed
        elif has_inst and inst_net is None:
            inst_net = signed

    return nat, tot_net, indiv_net, inst_net


def parse_hapi_close_report(paragraphs, title='', url='', ts=None):
    """Extract EGX close summary & investor activity from a Hapi Journal close article."""
    full_text = '\n'.join(paragraphs)
    # Must be an EGX closing report (not opening session "استهلت" and not Saudi/other exchange)
    if 'البورصة المصرية' not in full_text:
        return None
    if 'استهلت' in full_text[:300] and 'ختام' not in full_text[:400] and 'اختتمت' not in full_text[:400]:
        return None
    if not any(k in full_text[:500] for k in ('ختام', 'اختتمت', 'أغلقت', 'أغلق')):
        return None

    res = {}
    # Turnover & Trades
    m_turn = re.search(r'تداولات\s+البورصة\s+المصرية\s+([\d.,٠-٩]+)\s*(مليار|مليون|ألف|الف)?\s*جنيه', full_text)
    if m_turn:
        v = parse_egp_amount(m_turn.group(1), m_turn.group(2) or '')
        if v and v > 1e7:
            res['turnover_egp'] = v

    m_tr = re.search(r'من\s+خلال\s+([\d.,٠-٩]+)\s*(مليون|ألف|الف)?\s*عملية', full_text)
    if m_tr:
        v = parse_count(m_tr.group(1), m_tr.group(2) or '')
        if v and v > 1000:
            res['trades'] = v

    tot = {}
    indiv = {}
    inst = {}
    for p in paragraphs:
        parsed = parse_investor_paragraph(p)
        if not parsed:
            continue
        nat, t_net, iv_net, in_net = parsed
        if nat not in tot:
            tot[nat] = {'net': t_net}
        if iv_net is not None and nat not in indiv:
            indiv[nat] = {'net': iv_net}
        if in_net is not None and nat not in inst:
            inst[nat] = {'net': in_net}

    if len(tot) == 3:
        res['investors'] = {
            'total': tot,
            'individuals': indiv if len(indiv) == 3 else None,
            'institutions': inst if len(inst) == 3 else None,
        }
        if url:
            res['report_url'] = url
        if title:
            res['report_title'] = title
        if ts:
            res['report_ts'] = ts
        return res
    return None


def find_from_news_json():
    path = 'data/news.json'
    if not os.path.exists(path):
        return None
    try:
        data = json.load(open(path, encoding='utf-8'))
    except Exception:
        return None
    items = sorted(data.get('eg') or [], key=lambda x: x.get('ts') or 0, reverse=True)
    for it in items:
        url = it.get('url') or ''
        if 'hapijournal.com' not in url.lower():
            continue
        body = it.get('body') or []
        if isinstance(body, str):
            body = [p.strip() for p in body.splitlines() if p.strip()]
        if not body:
            continue
        parsed = parse_hapi_close_report(body, title=it.get('title') or '', url=url, ts=it.get('ts'))
        if parsed:
            return parsed
    return None


def find_from_hapi_rss():
    req = urllib.request.Request(HAPI_RSS, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
    root = ET.fromstring(raw)
    ns = {'content': 'http://purl.org/rss/1.0/modules/content/'}
    for item in root.findall('.//item'):
        title = (item.findtext('title') or '').strip()
        link = (item.findtext('link') or '').strip()
        enc = item.find('content:encoded', ns)
        body_html = enc.text if enc is not None and enc.text else (item.findtext('description') or '')
        paras = clean_html_paragraphs(body_html)
        parsed = parse_hapi_close_report(paras, title=title, url=link)
        if parsed:
            return parsed
    return None


def main():
    ov_path = 'data/egx/overview.json'
    meta_path = 'data/meta.json'
    if not os.path.exists(ov_path):
        print('overview.json missing; run tools/build_v2_data.py first')
        return
    ov = json.load(open(ov_path, encoding='utf-8'))

    parsed = find_from_news_json()
    if not parsed:
        try:
            parsed = find_from_hapi_rss()
        except Exception as e:
            print('Hapi RSS fetch skipped:', e)

    if not parsed:
        print('No EGX close report found; keeping existing overview.json')
        return

    # Never attach an older session's close report to a newer session date: the news feed
    # keeps yesterday's article around, and overview.json is rebuilt for the new date first.
    try:
        rts = parsed.get('report_ts')
        if rts and ov.get('date'):
            rdate = dt.datetime.fromtimestamp(int(rts), TZ).date().isoformat()
            if rdate != ov['date']:
                print('Close report belongs to', rdate, 'but the session is', ov['date'], '- keeping existing values')
                return
    except Exception as e:
        print('report date check skipped:', e)

    if parsed.get('trades'):
        ov['trades'] = parsed['trades']
    if parsed.get('turnover_egp'):
        ov['turnover_egp'] = parsed['turnover_egp']
    if parsed.get('investors'):
        # This writer runs after build_v2_data and would otherwise put an out-of-scale block
        # straight into the page: on 31/12 the report handed back -448bn for Egyptians' net on a
        # 5.2bn session. A nationality group cannot net more than three quarters of the session's
        # turnover; past that the block is dropped and the page shows the last published report.
        _inv = parsed['investors']
        _turn = ov.get('turnover_egp') or parsed.get('turnover_egp') or 0
        _nets = []
        for _g in ('total', 'individuals', 'institutions'):
            for _v in (_inv.get(_g) or {}).values():
                if isinstance(_v, dict) and _v.get('net') is not None:
                    try:
                        _nets.append(abs(float(_v.get('net'))))
                    except Exception:
                        pass
        if _nets and _turn and max(_nets) > float(_turn) * 0.75:
            print('investors dropped here too: figures out of scale against turnover', _turn)
            ov.pop('investors', None)
        else:
            ov['investors'] = _inv
    if parsed.get('report_url'):
        ov['report_url'] = parsed['report_url']
    if parsed.get('report_title'):
        ov['report_title'] = parsed['report_title']
    ov['source'] = 'EGX Daily Close (Hapi Journal) + Daily Bars'

    json.dump(ov, open(ov_path, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('EGX overview updated:', {
        'trades': ov.get('trades'),
        'turnover_egp': ov.get('turnover_egp'),
        'investors': ov.get('investors'),
    })

    if os.path.exists(meta_path):
        try:
            meta = json.load(open(meta_path, encoding='utf-8'))
            ml = meta.get('market_liquidity') or {}
            if ov.get('trades'):
                ml['trades'] = ov['trades']
            if ov.get('turnover_egp'):
                ml['turnover_egp'] = ov['turnover_egp']
            meta['market_liquidity'] = ml
            json.dump(meta, open(meta_path, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
        except Exception as e:
            print('meta.json update skipped:', e)


if __name__ == '__main__':
    main()
