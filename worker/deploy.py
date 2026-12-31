#!/usr/bin/env python3
"""Deploy the AlfaChart quotes worker with the Cloudflare API (no wrangler needed).

The API token is read from a file and never printed.
Usage: CF_TOKEN_FILE=/path/to/password ACCOUNT_ID=... python3 worker/deploy.py
"""
import json, os, sys, urllib.request, urllib.error, uuid

ACCT = os.environ.get('ACCOUNT_ID', '4950f4d49e143316a3a257ea5051f5cf')
NAME = 'egx-quotes'
TOK = open(os.environ['CF_TOKEN_FILE']).read().strip()
API = 'https://api.cloudflare.com/client/v4'
HERE = os.path.dirname(os.path.abspath(__file__))


def call(method, path, data=None, headers=None):
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header('Authorization', 'Bearer ' + TOK)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'ignore')[:400]
        dbg = ''
        if data:
            dbg = ' | ctype=%s | head=%r' % (req.get_header('Content-type'), data[:90])
        raise SystemExit('HTTP %s on %s %s: %s%s' % (e.code, method, path, body, dbg))


def kv_namespace():
    res = call('GET', '/accounts/%s/storage/kv/namespaces?per_page=100' % ACCT)
    for ns in res.get('result', []):
        if ns.get('title') == NAME:
            return ns['id']
    res = call('POST', '/accounts/%s/storage/kv/namespaces' % ACCT,
               data=json.dumps({'title': NAME}).encode(),
               headers={'Content-Type': 'application/json'})
    return res['result']['id']


def upload(ns_id):
    script = open(os.path.join(HERE, 'quotes-worker.js'), 'rb').read()
    meta = {'main_module': 'quotes-worker.js',
            'compatibility_date': '2026-12-01',
            'bindings': [{'type': 'kv_namespace', 'name': 'QUOTES', 'namespace_id': ns_id}]}
    boundary = '----alfa' + uuid.uuid4().hex
    parts = []
    parts.append(('--%s\r\nContent-Disposition: form-data; name="metadata"\r\n'
                  'Content-Type: application/json\r\n\r\n%s\r\n' % (boundary, json.dumps(meta))).encode())
    parts.append(('--%s\r\nContent-Disposition: form-data; name="quotes-worker.js"; filename="quotes-worker.js"\r\n'
                  'Content-Type: application/javascript+module\r\n\r\n' % boundary).encode())
    parts.append(script)
    parts.append(('\r\n--%s--\r\n' % boundary).encode())
    body = b''.join(parts)
    res = call('PUT', '/accounts/%s/workers/scripts/%s' % (ACCT, NAME), data=body,
               headers={'Content-Type': 'multipart/form-data; boundary=' + boundary})
    return res


def schedule():
    body = json.dumps([{'cron': '*/15 8-12 * * SUN-THU'}, {'cron': '*/5 * * * *'}]).encode()
    return call('PUT', '/accounts/%s/workers/scripts/%s/schedules' % (ACCT, NAME), data=body,
                headers={'Content-Type': 'application/json'})


def subdomain():
    res = call('GET', '/accounts/%s/workers/subdomain' % ACCT)
    return (res.get('result') or {}).get('subdomain')


def main():
    ns = kv_namespace()
    print('kv_namespace_id', ns)
    upload(ns)
    print('uploaded', NAME)
    schedule()
    print('crons set: */15 8-12 SUN-THU (EGX) + */5 * * * * (global)')
    sub = subdomain()
    print('worker_url', 'https://%s.%s.workers.dev' % (NAME, sub) if sub else '(no workers.dev subdomain)')


if __name__ == '__main__':
    main()
