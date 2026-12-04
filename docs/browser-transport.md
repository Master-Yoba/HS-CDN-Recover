# GitHub Pages transport check

On 2026-12-04 at 16:01 UTC, Chromium 156.0.8078.79 sent credential-free CORS GETs from `https://master-yoba.github.io` for build **37.0.0.254477**. All 23 requests reached an HTTP response. In every case DevTools reported `MissingAllowOriginHeader` and the page received `TypeError: Failed to fetch`. JavaScript needs the config, manifest and asset bytes to recover a client, so browser implementation stopped at Phase 0. The Python and PowerShell clients remain available.

## Blizzard CDN responses

Each row was requested on `us.cdn.blizzard.com`, `eu.cdn.blizzard.com` and `level3.ssl.blizzard.com`. All three returned the values below. The build and CDN config bodies also matched their pinned MD5 hashes in an independent HTTPS check.

| Pinned object | Request `Range` | HTTP | `Content-Length` | `Content-Range` |
| --- | --- | ---: | ---: | --- |
| Build config | absent | 200 | 836 | absent |
| CDN config | absent | 200 | 5501 | absent |
| Install manifest | absent | 200 | 3692602 | absent |
| Encoding manifest | absent | 200 | 2964247 | absent |
| Archive index | absent | 200 | 24748 | absent |
| Loose install object | `bytes=0-3` | 206 | 4 | `bytes 0-3/2101208` |
| Indexed archive entry | `bytes=69830650-69830653` | 206 | 4 | `bytes 69830650-69830653/268435360` |

Every CDN response had `Content-Type: binary/octet-stream`. The headers `Access-Control-Allow-Origin` and `Access-Control-Expose-Headers` were absent. All three hosts sent `Accept-Ranges: bytes` on the 200 responses. On the 206 responses only the Level3 host sent that header. DevTools saw the exact requested ranges, but the page could read neither the body nor the `Content-Range` header. Independent credential-free HTTPS GETs with the same origin and ranges returned exactly four bytes matching the BLTE signature for all six range requests.

## BlizzTrack responses

| Endpoint on `https://blizztrack.com` | HTTP | `Content-Type` | `Access-Control-Allow-Origin` | `Access-Control-Expose-Headers` |
| --- | ---: | --- | --- | --- |
| `/api/manifest/hsb/versions` | 200 | `application/json; charset=utf-8` | absent | absent |
| `/api/manifest/hsb/seqn?file=versions&page=1` | 200 | `application/json; charset=utf-8` | absent | absent |

A static version catalog could supply the hashes, but all three asset hosts would still block the page. These observations cover the sampled objects and network path on the date above. Browser file recovery, ZIP extraction, cancellation, memory use and a full English Windows install were outside the failed transport gate.

## Repeat the live check

From the repository root, run these commands in a Python virtual environment. Playwright is needed only for this diagnostic.

```sh
python -m pip install playwright==1.62.0
python -m playwright install chromium
python tests/browser_transport.py
```

Alternatively, pass `--chromium /path/to/chromium` to use an installed browser. The probe runs with Chromium's sandbox and TLS verification enabled. It opens an inert stylesheet as a top-level HTTPS document on the owner's existing Pages site. The domain root serves a 404 page with `connect-src 'self'`, which would block the probes before the CDN receives them.

The first JSON line identifies the browser, page and timestamp. Each remaining line includes the exact request URL, the browser-sent origin and range, selected DevTools response headers, the network or CORS error, and what JavaScript could read. A null `headers` field means no HTTP headers were captured. A null value *inside* a captured header map means that header was absent. For readable range responses, `js.rangeOK` checks HTTP 206, the exact exposed interval, total length covering the sample, the body length and the BLTE prefix. The script prints diagnostics even for rejected requests and writes no client files.
