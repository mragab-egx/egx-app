#!/usr/bin/env python3
"""Fail the build if a UI string can fall back to English in the Arabic app.

Checks, for each page given on the command line (default: preview and v2):
  1. every t('key') / data-i18n key exists in both the ar and the en dictionary;
  2. no ar value is left as plain English (a short allowlist covers ticker-style
     acronyms that are written the same in both languages).

Usage: python3 tools/check_i18n.py [file ...]
"""
import re
import sys

ALLOW_ASCII = {'VWAP', 'ATR', 'MACD', 'RSI', 'EMA', 'SMA', 'EGX', 'EGP', 'USD'}


def dict_text(html):
    i = html.index('const DICT = {')
    a0 = html.index('ar:{', i) + 4
    e0 = html.index('en:{', a0)
    end = html.index('\n};', e0)
    return html[a0:e0], html[e0 + 4:end]


def pairs(txt):
    return [(m.group(1), m.group(2)) for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*:\s*'([^']*)'", txt)]


def check(path):
    html = open(path, encoding='utf-8').read()
    ar_txt, en_txt = dict_text(html)
    ar = dict(pairs(ar_txt))
    en = dict(pairs(en_txt))
    used = set(re.findall(r"\bt\('([A-Za-z0-9_]+)'\)", html))
    used |= set(re.findall(r'data-i18n="([A-Za-z0-9_]+)"', html))

    problems = []
    for k in sorted(used):
        if k not in ar:
            problems.append('missing from ar: %s' % k)
        if k not in en:
            problems.append('missing from en: %s' % k)
    for k, v in pairs(ar_txt):
        if v and re.fullmatch(r'[A-Za-z0-9 ,.:%()/\-]+', v) and v not in ALLOW_ASCII:
            problems.append('ar value is still English: %s = %r' % (k, v))

    print('%s: %d keys used, ar %d, en %d' % (path, len(used), len(ar), len(en)))
    for p in problems:
        print('  FAIL ' + p)
    return not problems


def main():
    files = sys.argv[1:] or ['preview/index.html', 'v2/index.html']
    ok = True
    for f in files:
        ok = check(f) and ok
    print('OK' if ok else 'FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
