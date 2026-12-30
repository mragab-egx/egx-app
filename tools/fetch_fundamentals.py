"""Fetch real free EGX company fundamentals from TradingView Egypt Scanner.

Writes `data/egx/fundamentals.json` keyed by ticker with:
- sector, sector_ar, industry, industry_ar
- market_cap, pe, pb, eps, roe
- dividend_yield, dividend_per_share, pays_dividends
- revenue_ttm, net_income_ttm, total_debt, total_assets, total_equity
- high_52w, low_52w, shares_outstanding, employees

Free public scanner endpoint (no API key required). Fail-soft if unreachable.
"""
import json
import os
import datetime as dt
import urllib.request

URL = 'https://scanner.tradingview.com/egypt/scan'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'

SECTOR_AR = {
    'Finance': 'الخدمات المالية والبنوك',
    'Real Estate': 'العقارات والتطوير العقاري',
    'Process Industries': 'الصناعات التحويلية والكيماويات',
    'Consumer Non-Durables': 'الأغذية والمنتجات الاستهلاكية',
    'Industrial Services': 'الخدمات الصناعية والإنشاءات',
    'Non-Energy Minerals': 'مواد البناء والتعدين',
    'Health Technology': 'الرعاية الصحية والأدوية',
    'Consumer Services': 'السياحة والترفيه والخدمات',
    'Producer Manufacturing': 'الصناعات الهندسية والتصنيع',
    'Commercial Services': 'الخدمات التجارية',
    'Distribution Services': 'التوزيع والتجارة',
    'Retail Trade': 'تجارة التجزئة',
    'Transportation': 'النقل والشحن',
    'Communications': 'الاتصالات والإعلام',
    'Technology Services': 'التكنولوجيا والبرمجيات',
    'Energy Minerals': 'الطاقة والبترول',
    'Utilities': 'المرافق والطاقة',
    'Consumer Durables': 'السلع المعمرة والمنسوجات',
    'Electronic Technology': 'التكنولوجيا الإلكترونية',
    'Health Services': 'الخدمات الصحية والمستشفيات',
    'Miscellaneous': 'متنوع',
}

# TradingView files property developers under its 'Finance' sector, so 33 companies
# (TMGH, PHDC, AALR ...) were grouped with the banks on the heatmap and the stock card.
# The industry is the specific truth, so it wins for these.
SECTOR_FROM_INDUSTRY = {
    'Real Estate Development': 'Real Estate',
}

INDUSTRY_AR = {
    'Real Estate Development': 'التطوير العقاري',
    'Major Banks': 'البنوك الكبرى',
    'Regional Banks': 'البنوك الإقليمية',
    'Finance/Rental/Leasing': 'التمويل والتأجير التمويلي',
    'Financial Conglomerates': 'الخدمات المالية غير المصرفية',
    'Investment Banks/Brokers': 'بنوك الاستثمار والسمسرة',
    'Investment Managers': 'إدارة الأصول والاستثمار',
    'Multi-Line Insurance': 'التأمين',
    'Chemicals: Agricultural': 'الأسمدة والكيماويات الزراعية',
    'Chemicals: Major Diversified': 'البتروكيماويات والكيماويات',
    'Chemicals: Specialty': 'الكيماويات المتخصصة',
    'Construction Materials': 'مواد البناء والأسمنت',
    'Engineering & Construction': 'المقاولات والإنشاءات الهندسية',
    'Steel': 'الحديد والصلب',
    'Aluminum': 'الألومنيوم والمعادن',
    'Food: Major Diversified': 'الأغذية والمشروبات',
    'Food: Specialty/Candy': 'الصناعات الغذائية',
    'Agricultural Commodities/Milling': 'المطاحن والسلع الزراعية',
    'Beverages: Non-Alcoholic': 'المشروبات والعصائر',
    'Tobacco': 'التبغ والدخان',
    'Pharmaceuticals: Major': 'الأدوية والصناعات الدوائية',
    'Pharmaceuticals: Generic': 'الأدوية',
    'Hospital/Nursing Management': 'المستشفيات والرعاية الصحية',
    'Hotels/Resorts/Cruise lines': 'الفنادق والمنتجعات السياحية',
    'Marine Shipping': 'الشحن البحري والموانئ',
    'Telecommunications Equipment': 'معدات الاتصالات',
    'Major Telecommunications': 'الاتصالات',
    'Wireless Telecommunications': 'الاتصالات اللاسلكية',
    'Textiles': 'الغزل والنسيج',
    'Apparel/Footwear': 'الملابس الجاهزة',
    'Electrical Products': 'الكابلات والمنتجات الكهربائية',
    'Industrial Machinery': 'الآلات والمعدات الصناعية',
    'Oil Refining/Marketing': 'تكرير وتسويق البترول',
    'Oilfield Services/Equipment': 'خدمات البترول والغاز',
    'Gas Distributors': 'توزيع الغاز الطبيعي',
    'Pulp & Paper': 'الورق والتعبئة والتغليف',
    'Containers/Packaging': 'التعبئة والتغليف',
    'Information Technology Services': 'خدمات تكنولوجيا المعلومات',
    'Packaged Software': 'البرمجيات والتكنولوجيا المالية',
    'Publishing: Newspapers': 'الصحافة والإعلام',
    'Broadcasting': 'الإعلام والبث',
    'Home Furnishings': 'الأثاث والمفروشات',
    'Building Products': 'منتجات البناء والسيراميك',
    'Metal Fabrication': 'تشكيل المعادن',
    'Medical Distributors': 'توزيع المستلزمات الطبية',
    'Wholesale Distributors': 'تجارة الجملة والتوزيع',
    'Food Retail': 'تجزئة الأغذية',
    'Specialty Stores': 'متاجر التجزئة المتخصصة',
    'Motor Vehicles': 'السيارات والمركبات',
    'Auto Parts: OEM': 'مكونات السيارات',
    'Other Consumer Services': 'خدمات تعليمية واستهلاكية',
    'Miscellaneous Commercial Services': 'خدمات تجارية متنوعة',
    'Miscellaneous Manufacturing': 'صناعات متنوعة',
    'Real Estate Investment Trusts': 'الاستثمار العقاري',
}

COLS = [
    'name', 'description', 'sector', 'industry',
    'market_cap_basic', 'price_earnings_ttm', 'price_book_fq',
    'earnings_per_share_basic_ttm', 'earnings_per_share_basic_fq', 'return_on_equity',
    'dividends_yield_current', 'dividends_per_share_fq',
    'total_revenue_ttm', 'total_revenue_fq', 'total_revenue_fq_h',
    'net_income_ttm', 'net_income_fq', 'net_income_fq_h',
    'net_income_fy_h', 'total_revenue_fy_h',
    'net_margin_ttm', 'net_income_yoy_growth_fq', 'net_income_qoq_growth_fq',
    'total_debt_fq', 'debt_to_equity_fq', 'net_debt_fq', 'cash_n_short_term_invest_fq',
    'total_assets_fq', 'total_equity_fq',
    'price_52_week_high', 'price_52_week_low',
    'total_shares_outstanding_fundamental', 'number_of_employees',
    'earnings_release_date', 'fundamental_currency_code',
]


def clean_num(v, nd=2):
    if v is None:
        return None
    try:
        f = float(v)
        if f != f:  # NaN
            return None
        return round(f, nd)
    except Exception:
        return None


def clean_hist(arr, limit=4):
    if not isinstance(arr, list):
        return None
    out = []
    for x in arr[:limit]:
        v = clean_num(x, 0)
        out.append(v)
    return out if any(v is not None for v in out) else None


def quarter_labels(rel_ts, count=4):
    if not rel_ts:
        return None
    try:
        # Earnings are typically released ~40-65 days after quarter end
        qend = dt.datetime.fromtimestamp(float(rel_ts), dt.timezone.utc) - dt.timedelta(days=60)
        q = (qend.month - 1) // 3 + 1
        y = qend.year
        labels = []
        for _ in range(count):
            labels.append(f'Q{q} {str(y)[-2:]}')
            q -= 1
            if q == 0:
                q = 4
                y -= 1
        return labels
    except Exception:
        return None


def annual_series(y_ni_raw, y_rev_raw, q_ni, rel_ts, keep=5):
    """The last five fiscal years, with the year label proved by matching four quarters.

    TradingView returns fiscal-year totals newest first but no dates for them, so a year label
    taken from the array position would be a guess. Each annual total is matched against the sum
    of four consecutive quarters from the same series; when no window matches, that year's label
    stays None and the app says so rather than printing a made-up year.
    """
    if not y_ni_raw:
        return None, None, None
    ql = quarter_labels(rel_ts, len(q_ni) if q_ni else 0) or []
    ys, yr, yy = [], [], []
    for idx, val in enumerate(y_ni_raw):
        if val is None:
            continue
        year = None
        if q_ni:
            for k in range(0, max(0, len(q_ni) - 3)):
                win = q_ni[k:k + 4]
                if any(w is None for w in win):
                    continue
                tot = sum(win)
                if tot and abs(tot - val) <= max(abs(val) * 0.02, 1):
                    lbl = ql[k + 3] if len(ql) > k + 3 else None
                    if lbl:
                        year = 2000 + int(lbl.split(' ')[-1])
                    break
        ys.append(val)
        yr.append(y_rev_raw[idx] if y_rev_raw and idx < len(y_rev_raw) else None)
        yy.append(year)
        if len(ys) >= keep:
            break
    return (ys or None), (yr or None), (yy or None)


def main():
    payload = json.dumps({
        'filter': [{'left': 'exchange', 'operation': 'equal', 'right': 'EGX'}],
        'columns': COLS,
        'sort': {'sortBy': 'name', 'sortOrder': 'asc'},
        'range': [0, 500],
    }).encode('utf-8')
    req = urllib.request.Request(
        URL,
        data=payload,
        headers={'Content-Type': 'application/json', 'User-Agent': UA},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode('utf-8'))

    out = {}
    for row in data.get('data') or []:
        d = row.get('d') or []
        if len(d) < len(COLS):
            continue
        rec = dict(zip(COLS, d))
        tk = (rec.get('name') or '').strip().upper()
        if not tk:
            continue
        sec = rec.get('sector') or None
        ind = rec.get('industry') or None
        if ind in SECTOR_FROM_INDUSTRY:
            sec = SECTOR_FROM_INDUSTRY[ind]
        div_y = clean_num(rec.get('dividends_yield_current'), 2)
        div_ps = clean_num(rec.get('dividends_per_share_fq'), 4)
        pays_div = None
        if div_y is not None:
            pays_div = (div_y > 0)
        elif div_ps is not None:
            pays_div = (div_ps > 0)

        q_ni = clean_hist(rec.get('net_income_fq_h'), 20)
        q_rev8 = clean_hist(rec.get('total_revenue_fq_h'), 20)
        y_ni_raw = clean_hist(rec.get('net_income_fy_h'), 12)
        y_rev_raw = clean_hist(rec.get('total_revenue_fy_h'), 12)
        y_ni, y_rev, y_years = annual_series(y_ni_raw, y_rev_raw, q_ni, rec.get('earnings_release_date'))
        q_rev = clean_hist(rec.get('total_revenue_fq_h'), 4)
        q_lbl = quarter_labels(rec.get('earnings_release_date'), len(q_ni) if q_ni else 4)

        out[tk] = {
            'sector': sec,
            'sector_ar': SECTOR_AR.get(sec, sec) if sec else None,
            'industry': ind,
            'industry_ar': INDUSTRY_AR.get(ind, ind) if ind else None,
            'currency': rec.get('fundamental_currency_code') or 'EGP',
            'market_cap': clean_num(rec.get('market_cap_basic'), 0),
            'pe': clean_num(rec.get('price_earnings_ttm'), 2),
            'pb': clean_num(rec.get('price_book_fq'), 2),
            'eps': clean_num(rec.get('earnings_per_share_basic_ttm'), 2),
            'eps_fq': clean_num(rec.get('earnings_per_share_basic_fq'), 2),
            'roe': clean_num(rec.get('return_on_equity'), 2),
            'net_margin': clean_num(rec.get('net_margin_ttm'), 2),
            'dividend_yield': div_y,
            'dividend_ps': div_ps,
            'pays_dividends': pays_div,
            'revenue_ttm': clean_num(rec.get('total_revenue_ttm'), 0),
            'revenue_fq': clean_num(rec.get('total_revenue_fq'), 0),
            'net_income_ttm': clean_num(rec.get('net_income_ttm'), 0),
            'net_income_fq': clean_num(rec.get('net_income_fq'), 0),
            'ni_yoy_fq': clean_num(rec.get('net_income_yoy_growth_fq'), 1),
            'ni_qoq_fq': clean_num(rec.get('net_income_qoq_growth_fq'), 1),
            'q_ni': q_ni,
            'q_rev': q_rev8,
            'y_ni': y_ni,
            'y_rev': y_rev,
            'y_years': y_years,
            'q_rev': q_rev,
            'q_labels': q_lbl,
            'total_debt': clean_num(rec.get('total_debt_fq'), 0),
            'debt_to_equity': clean_num(rec.get('debt_to_equity_fq'), 2),
            'net_debt': clean_num(rec.get('net_debt_fq'), 0),
            'cash': clean_num(rec.get('cash_n_short_term_invest_fq'), 0),
            'total_assets': clean_num(rec.get('total_assets_fq'), 0),
            'total_equity': clean_num(rec.get('total_equity_fq'), 0),
            'high_52w': clean_num(rec.get('price_52_week_high'), 2),
            'low_52w': clean_num(rec.get('price_52_week_low'), 2),
            'shares': clean_num(rec.get('total_shares_outstanding_fundamental'), 0),
            'employees': int(rec['number_of_employees']) if rec.get('number_of_employees') else None,
        }

    os.makedirs('data/egx', exist_ok=True)
    payload_out = {
        'updated': dt.datetime.now(dt.timezone(dt.timedelta(hours=2))).isoformat(timespec='seconds'),
        'source': 'TradingView EGX Scanner',
        'count': len(out),
        'items': out,
    }
    with open('data/egx/fundamentals.json', 'w', encoding='utf-8') as f:
        json.dump(payload_out, f, ensure_ascii=False, separators=(',', ':'))
    print('fundamentals saved:', len(out), 'companies')


if __name__ == '__main__':
    main()
