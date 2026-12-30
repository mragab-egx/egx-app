# Building AlfaChart with the live-site wrapper

The APK 2.1.0 shipped a frozen copy of the site inside `assets/` (round 141, data from
28/12). This change makes the wrapper load the live site, so every fix and every data
refresh reaches the phone without a new install. The bundled assets stay, but only as an
offline fallback when the first load fails.

## What changes

`android/src/com/alfachart/egx/MainActivity.java`
1. `START_URL` points at `https://mragab-egx.github.io/egx-app/preview/index.html`.
2. The live host is treated as internal in `shouldOverrideUrlLoading`, otherwise Android
   hands the URL to Chrome and the app opens the browser instead of itself.
3. `onReceivedError` (main frame only) falls back to `https://app.alfachart.local/preview/index.html`,
   which the existing `serveAsset()` interception already serves from `assets/`.
4. A "reload" is available from the bridge, so a stale page can be refreshed without a reinstall.

`android/AndroidManifest.xml`
- `versionCode 4`, `versionName 3.0.0`.

Icons
- Launcher icon: unchanged (`@mipmap/ic_launcher`), regenerate only if the artwork changes.
- Notification small icon: `icon-badge.png` (monochrome, transparent) is already in the repo
  root and served by the site; the wrapper does not need it.

## Signing — this is the part that decides the install path

| APK | Signed by | SHA-256 |
|---|---|---|
| 1.0.3 … 1.0.8 | `CN=Mohamed Ragab, OU=AlfaChart, O=AlfaChart, L=Alexandria` | `53:CF:D3:17:…:74:7F` |
| 2.0.0, 2.1.0 | `CN=AlfaChart, OU=EGX, O=AlfaChart, L=Cairo` | `BC:87:E7:71:…:04:36` |

The only keystore in the repository secrets (`ALFACHART_KEYSTORE_B64`, alias `alfachart`)
is the **1.0.x** key, confirmed by the `apk-sign-check` run of 30/12 15:14 Cairo. The
2.x key is not in the repo, in the secrets, or anywhere reachable from this workspace.

So a build signed with what we have will be **refused as an update** over 2.1.0
(`INSTALL_FAILED_UPDATE_INCOMPATIBLE`). Two ways forward:

- **A. Fresh install with the key we hold.** He uninstalls 2.1.0 first. Local data inside
  the old app (watchlist, alerts, drawings, settings) is lost — it also would not carry
  over, because the old build ran on the virtual host `app.alfachart.local` and the new one
  runs on `mragab-egx.github.io`.
- **B. Side-by-side.** Bump the package to `com.alfachart.egx2`, keep the old app installed
  as a backup, and remove it when the new one is settled. No data loss, both icons on the
  launcher for a while.

If the 2.x keystore is found, nothing above applies: sign with it and the update installs
straight over 2.1.0.

## How to build

This workspace has no Android SDK (no `aapt2`, no `build-tools`), so the APK has to be
built where the SDK exists:

```
# in a directory holding this repo's android/ sources
sdkmanager --install "platforms;android-34" "build-tools;34.0.0"
aapt2 compile --dir res -o res.zip
# ... or simply open android/ in Android Studio and Build > Build APK(s)
apksigner sign --ks alfachart.jks --ks-key-alias alfachart --out AlfaChart-3.0.0.apk app-release-unsigned.apk
apksigner verify --print-certs AlfaChart-3.0.0.apk
```

A CI job would do the same on a GitHub runner, but pushing a workflow file needs the
`workflow` token scope, which the current token does not have.
