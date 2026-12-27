"""Build a signed, production-ready AlfaChart Android APK using Android SDK tools.

Zero Maven/network dependency: uses preinstalled aapt2, javac, d8, zipalign, apksigner.
Packages:
- Clean production index.html (derived from preview/index.html without [معاينة] prefix)
- Local lwc.js, icon-192.png, config.json, v2/assets/logos/*
- Offline-ready EGX + Global + News + Fundamentals + Overview + 5Y daily & intraday JSON data
- Native launcher icons in all mipmap densities (mdpi..xxxhdpi)
- Signed with persistent release keystore (android/alfachart-release.keystore)
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANDROID_DIR = os.path.join(ROOT, 'android')
BUILD_DIR = os.path.join(ANDROID_DIR, 'build')
ASSETS_DIR = os.path.join(BUILD_DIR, 'assets')
RES_DIR = os.path.join(BUILD_DIR, 'res')

SDK = os.environ.get('ANDROID_HOME', '/opt/android-sdk')
BT = os.path.join(SDK, 'build-tools', '35.0.0')
PLAT = os.path.join(SDK, 'platforms', 'android-35', 'android.jar')
AAPT2 = os.path.join(BT, 'aapt2')
D8 = os.path.join(BT, 'd8')
ZIPALIGN = os.path.join(BT, 'zipalign')
APKSIGNER = os.path.join(BT, 'apksigner')

KEYSTORE = os.path.join(ANDROID_DIR, 'alfachart-release.keystore')
KEY_ALIAS = 'alfachart'
KEY_PASS = 'alfachart2026'
OUT_APK = os.path.join(ANDROID_DIR, 'AlfaChart-v2.0.apk')


def run(cmd, cwd=ROOT):
    print('>', ' '.join(cmd))
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        print('STDOUT:', r.stdout)
        print('STDERR:', r.stderr)
        sys.exit(r.returncode)
    return r


def validate_html_js(html_text):
    scripts = re.findall(r'<script[^>]*>(.*?)</script>', html_text, re.S)
    for idx, s in enumerate(scripts):
        if not s.strip():
            continue
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False, encoding='utf-8') as tf:
            tf.write(s)
            p = tf.name
        try:
            r = subprocess.run(['node', '--check', p], capture_output=True, text=True)
            if r.returncode != 0:
                print(f'JS syntax error in script #{idx}:\n{r.stderr}')
                sys.exit(1)
        finally:
            os.unlink(p)
    print(f'JS syntax OK ({len(scripts)} script blocks)')


def generate_icons(dst_res):
    src_icon = os.path.join(ROOT, 'icon-512-v2.png')
    if not os.path.exists(src_icon):
        src_icon = os.path.join(ROOT, 'icon-512.png')
    im = Image.open(src_icon).convert('RGBA')
    sizes = {
        'mipmap-mdpi': 48,
        'mipmap-hdpi': 72,
        'mipmap-xhdpi': 96,
        'mipmap-xxhdpi': 144,
        'mipmap-xxxhdpi': 192,
    }
    for folder, sz in sizes.items():
        d = os.path.join(dst_res, folder)
        os.makedirs(d, exist_ok=True)
        sq = im.resize((sz, sz), Image.Resampling.LANCZOS)
        sq.save(os.path.join(d, 'ic_launcher.png'), 'PNG')

        # Circular mask for ic_launcher_round.png
        mask = Image.new('L', (sz, sz), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, sz - 1, sz - 1), fill=255)
        rnd = Image.new('RGBA', (sz, sz), (0, 0, 0, 0))
        rnd.paste(sq, (0, 0), mask)
        rnd.save(os.path.join(d, 'ic_launcher_round.png'), 'PNG')
    print('Launcher icons generated (mdpi..xxxhdpi)')


def stage_assets():
    if os.path.exists(ASSETS_DIR):
        shutil.rmtree(ASSETS_DIR)
    os.makedirs(os.path.join(ASSETS_DIR, 'preview'), exist_ok=True)

    # 1) Clean production HTML from preview/index.html
    html = open(os.path.join(ROOT, 'preview', 'index.html'), encoding='utf-8').read()
    html = html.replace("document.title = '[معاينة] ' + document.title;", "document.title = 'AlfaChart';")
    validate_html_js(html)
    with open(os.path.join(ASSETS_DIR, 'preview', 'index.html'), 'w', encoding='utf-8') as f:
        f.write(html)

    # 2) Core root assets
    for fn in ('lwc.js', 'icon-192.png', 'config.json'):
        src = os.path.join(ROOT, fn)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(ASSETS_DIR, fn))

    # 3) Company logos
    src_logos = os.path.join(ROOT, 'v2', 'assets', 'logos')
    if os.path.isdir(src_logos):
        shutil.copytree(src_logos, os.path.join(ASSETS_DIR, 'v2', 'assets', 'logos'))

    # 4) Fast offline-ready core data bundle (keeps APK ~1.5 MB, well under 4 MB)
    # Per-stock 5Y daily & intraday candles stream live from GitHub Pages via jget()
    dst_data = os.path.join(ASSETS_DIR, 'data')
    os.makedirs(dst_data, exist_ok=True)
    for fn in ('meta.json', 'index.json', 'news.json', 'alerts.json'):
        src = os.path.join(ROOT, 'data', fn)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(dst_data, fn))
    for sub in ('egx', 'global'):
        src = os.path.join(ROOT, 'data', sub)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dst_data, sub))
    # Bundle main EGX index series so Home & Index charts render instantaneously even offline
    dst_s = os.path.join(dst_data, 's')
    os.makedirs(dst_s, exist_ok=True)
    for idx_fn in ('EGX30.json', 'EGX70.json', 'EGX100.json', 'EGX30C.json', 'EGX33.json'):
        src = os.path.join(ROOT, 'data', 's', idx_fn)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(dst_s, idx_fn))

    print('Staged lean Android web & data assets cleanly')


def ensure_keystore():
    if os.path.exists(KEYSTORE):
        return
    run([
        'keytool', '-genkeypair', '-v',
        '-keystore', KEYSTORE,
        '-alias', KEY_ALIAS,
        '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000',
        '-storepass', KEY_PASS, '-keypass', KEY_PASS,
        '-dname', 'CN=AlfaChart, OU=EGX, O=AlfaChart, L=Cairo, ST=Cairo, C=EG',
    ])


def main():
    if os.path.exists(BUILD_DIR):
        shutil.rmtree(BUILD_DIR)
    os.makedirs(BUILD_DIR, exist_ok=True)

    # Stage resources + icons + web assets
    shutil.copytree(os.path.join(ANDROID_DIR, 'res'), RES_DIR)
    generate_icons(RES_DIR)
    stage_assets()

    # Compile Android resources
    res_zip = os.path.join(BUILD_DIR, 'res.zip')
    run([AAPT2, 'compile', '--dir', RES_DIR, '-o', res_zip])

    gen_src = os.path.join(BUILD_DIR, 'gen')
    os.makedirs(gen_src, exist_ok=True)
    base_apk = os.path.join(BUILD_DIR, 'base.apk')
    run([
        AAPT2, 'link',
        '-I', PLAT,
        '--manifest', os.path.join(ANDROID_DIR, 'AndroidManifest.xml'),
        '-A', ASSETS_DIR,
        '--java', gen_src,
        '--min-sdk-version', '24',
        '--target-sdk-version', '35',
        '--auto-add-overlay',
        '-o', base_apk,
        res_zip,
    ])

    # Compile Java sources (MainActivity.java + generated R.java)
    classes_dir = os.path.join(BUILD_DIR, 'classes')
    os.makedirs(classes_dir, exist_ok=True)
    java_files = [
        os.path.join(ANDROID_DIR, 'src', 'com', 'alfachart', 'egx', 'MainActivity.java'),
        os.path.join(gen_src, 'com', 'alfachart', 'egx', 'R.java'),
    ]
    run([
        'javac', '--release', '11',
        '-classpath', PLAT,
        '-d', classes_dir,
    ] + java_files)

    # Dex with d8
    dex_dir = os.path.join(BUILD_DIR, 'dex')
    os.makedirs(dex_dir, exist_ok=True)
    class_files = []
    for root_d, _, files in os.walk(classes_dir):
        for f in files:
            if f.endswith('.class'):
                class_files.append(os.path.join(root_d, f))
    run([D8, '--min-api', '24', '--lib', PLAT, '--output', dex_dir] + class_files)

    # Insert classes.dex into APK
    with zipfile.ZipFile(base_apk, 'a', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(os.path.join(dex_dir, 'classes.dex'), 'classes.dex')

    # Align APK
    aligned_apk = os.path.join(BUILD_DIR, 'aligned.apk')
    run([ZIPALIGN, '-f', '-p', '4', base_apk, aligned_apk])

    # Sign APK (v1 + v2 + v3)
    ensure_keystore()
    run([
        APKSIGNER, 'sign',
        '--ks', KEYSTORE,
        '--ks-key-alias', KEY_ALIAS,
        '--ks-pass', 'pass:' + KEY_PASS,
        '--key-pass', 'pass:' + KEY_PASS,
        '--out', OUT_APK,
        aligned_apk,
    ])

    # Verify APK signature
    vr = run([APKSIGNER, 'verify', '--verbose', OUT_APK])
    size_mb = os.path.getsize(OUT_APK) / (1024 * 1024)
    print(f'\nSUCCESS! Signed APK built: {OUT_APK} ({size_mb:.2f} MB)')
    print(vr.stdout.strip())


if __name__ == '__main__':
    main()
