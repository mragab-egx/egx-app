#!/usr/bin/env python3
"""Fail the build when a UI string can only appear in one language.

Rules checked for every page given (default: preview and v2):
  1. every t('key') and data-i18n key exists in both the ar and the en dictionary;
  2. no ar value is left as plain English (a short allowlist covers acronyms
     that are written the same in both languages);
  3. no Arabic string is written straight into the page instead of going through
     the dictionary. tools/i18n_baseline.txt holds the ones still to be moved:
     a string already listed there is reported as debt, a new one fails the build.

Usage: python3 tools/check_i18n.py [file ...]
"""
import os
import re
import sys

ALLOW_ASCII = {'VWAP', 'ATR', 'MACD', 'RSI', 'EMA', 'SMA', 'EGX', 'EGP', 'USD'}
ARABIC = re.compile(r'[\u0600-\u06FF]')
BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'i18n_baseline.txt')


def dict_parts(html):
    i = html.index('const DICT = {')
    a0 = html.index('ar:{', i) + 4
    e0 = html.index('en:{', a0)
    end = html.index('\n};', e0)
    return html[a0:e0], html[e0 + 4:end], html[:i] + html[end:]


def pairs(txt):
    return [(m.group(1), m.group(2)) for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*:\s*'([^']*)'", txt)]


def load_baseline():
    if not os.path.exists(BASELINE):
        return set()
    with open(BASELINE, encoding='utf-8') as f:
        return {ln.rstrip('\n') for ln in f if ln.strip() and not ln.startswith('#')}


def check(path, baseline):
    html = open(path, encoding='utf-8').read()
    ar_txt, en_txt, body = dict_parts(html)
    ar = dict(pairs(ar_txt))
    en = dict(pairs(en_txt))
    used = set(re.findall(r"\bt\('([A-Za-z0-9_]+)'\)", html))
    used |= set(re.findall(r'data-i18n="([A-Za-z0-9_]+)"', html))

    fails, debt = [], []
    for k in sorted(used):
        if k not in ar:
            fails.append('missing from ar: %s' % k)
        if k not in en:
            fails.append('missing from en: %s' % k)
    for k, v in pairs(ar_txt):
        if v and re.fullmatch(r'[A-Za-z0-9 ,.:%()/\-]+', v) and v not in ALLOW_ASCII:
            fails.append('ar value is still English: %s = %r' % (k, v))

    body = re.sub(r"window\.__PREVIEW_ROUND__ = '[^']*';", '', body)  # preview build marker, not UI copy
    hard = set()
    for m in re.finditer(r"'([^'\\\n]{2,120})'", body):
        lit = m.group(1)
        if ARABIC.search(lit) and not lit.startswith('[معاينة]'):
            hard.add(lit.strip())
    for lit in sorted(hard):
        if lit in baseline:
            debt.append(lit)
        else:
            fails.append('Arabic written into the page, not in the dictionary: %r' % lit)

    print('%s: %d keys used, ar %d, en %d, %d Arabic literals still hard-coded'
          % (path, len(used), len(ar), len(en), len(hard)))
    for f in fails:
        print('  FAIL ' + f)
    if debt:
        print('  debt (in tools/i18n_baseline.txt): %d' % len(debt))
    return not fails


def main():
    files = sys.argv[1:] or ['preview/index.html', 'v2/index.html']
    baseline = load_baseline()
    ok = True
    for f in files:
        ok = check(f, baseline) and ok
    print('OK' if ok else 'FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
