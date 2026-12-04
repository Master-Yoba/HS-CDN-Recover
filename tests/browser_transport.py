"""Live Phase 0 diagnostic. Prints transport metadata only. See the README."""
import argparse
import json
from datetime import datetime, timezone

from playwright.sync_api import sync_playwright

ORIGIN = "https://master-yoba.github.io"
# An inert, live document on the Pages origin. The root 404 has connect-src self.
PAGES_DOCUMENT = ORIGIN + "/dpi-checkers/assets/css/style.css"
HOSTS = ("us.cdn.blizzard.com", "eu.cdn.blizzard.com", "level3.ssl.blizzard.com")

# 37.0.0.254477. The install and encoding keys come from the build config.
# The index is the first archive in the pinned CDN config. Its entry for
# 000caba47975e2024b31f4d2f1cdbede starts at 69830650 (encoded size 8949).
ARCHIVE = "0603d5095d6b33b5f68638921f3481b9"
SAMPLES = (
    ("build config", "config", "58d0dca4d0a68f26f0d651bac5fe39e9", None),
    ("CDN config", "config", "95c271b1b526686cfbc88e825cb7e85a", None),
    ("install", "data", "ea6679cd6441c0381bf0e345b3518089", None),
    ("encoding", "data", "e7fa17d323d3fd2a698e0050ad732e53", None),
    ("index", "data", ARCHIVE + ".index", None),
    ("loose", "data", "5f9754e72d02289f23ae50f24e50810a", (0, 3)),
    ("archive", "data", ARCHIVE, (69830650, 69830653)),
)
HEADERS = (
    "access-control-allow-origin", "access-control-expose-headers",
    "access-control-allow-headers", "content-range", "accept-ranges",
    "content-length", "content-type",
)


def targets():
    for host in HOSTS:
        for label, kind, key, span in SAMPLES:
            yield label, f"https://{host}/tpr/hs/{kind}/{key[:2]}/{key[2:4]}/{key}", span
    for label, endpoint in (("versions", "versions"), ("history", "seqn?file=versions&page=1")):
        yield label, f"https://blizztrack.com/api/manifest/hsb/{endpoint}", None


# Let Chromium set Origin and enforce CORS. Reject an ignored Range before
# reading its body. Four bytes suffice to identify a BLTE object at the offset.
FETCH = r"""
async ({url, span}) => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
        const headers = span ? {Range: `bytes=${span[0]}-${span[1]}`} : {};
        const r = await fetch(url, {
            mode: 'cors', credentials: 'omit', headers, signal: controller.signal
        });
        const cr = r.headers.get('Content-Range');
        const result = {status: r.status, contentRange: cr};
        if (span && r.status !== 206) return {...result, rangeOK: false};
        const reader = r.body.getReader();
        let length = 0;
        const magic = [];
        for (;;) {
            const {done, value} = await reader.read();
            if (done) break;
            length += value.length;
            if (span && length > 4) return {...result, rangeOK: false};
            if (span) magic.push(...value);
        }
        result.bytes = length;
        if (span) {
            const m = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(cr);
            result.rangeOK = Boolean(m && +m[1] === span[0] && +m[2] === span[1]
                && +m[3] > span[1] && length === span[1] - span[0] + 1
                && String.fromCharCode(...magic) === 'BLTE');
        }
        return result;
    } catch (e) {
        return {error: String(e)};
    } finally {
        clearTimeout(timeout);
        controller.abort();
    }
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="path to a system Chromium executable")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium, chromium_sandbox=True)
        page = browser.new_page(service_workers="block")
        landing = page.goto(PAGES_DOCUMENT, wait_until="domcontentloaded")
        if not landing.ok:
            raise RuntimeError(f"Pages document returned HTTP {landing.status}")
        if not page.evaluate("location.origin === 'https://master-yoba.github.io' && isSecureContext"):
            raise RuntimeError("Could not establish the HTTPS Pages origin")
        print(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), "chromium": browser.version,
                          "origin": ORIGIN, "document": page.url, "documentStatus": landing.status}), flush=True)

        # DevTools can report response headers and CORS reasons even when the
        # page receives only a TypeError. ExtraInfo events may arrive first.
        session = page.context.new_cdp_session(page)
        events = {name: {} for name in ("requestWillBeSent", "requestWillBeSentExtraInfo",
                                        "responseReceivedExtraInfo", "loadingFailed")}
        for name, records in events.items():
            session.on("Network." + name, lambda event, dest=records: dest.update({event["requestId"]: event}))
        session.send("Network.enable")
        results = [(label, url, page.evaluate(FETCH, {"url": url, "span": span}))
                   for label, url, span in targets()]
        # Flush pending Network events on this session after the last fetch settles.
        session.send("Runtime.evaluate", {"expression": "0"})
        for label, url, js in results:
            ids = [rid for rid, event in events["requestWillBeSent"].items()
                   if event["request"]["url"] == url and event["request"]["method"] == "GET"]
            rid = ids[-1] if ids else None
            request = events["requestWillBeSentExtraInfo"].get(rid, {})
            response = events["responseReceivedExtraInfo"].get(rid, {})
            failure = events["loadingFailed"].get(rid, {})
            sent = {k.lower(): v for k, v in request.get("headers", {}).items()}
            received = {k.lower(): v for k, v in response.get("headers", {}).items()}
            print(json.dumps({"sample": label, "url": url, "origin": sent.get("origin"),
                              "range": sent.get("range"), "status": response.get("statusCode"),
                              "headers": {key: received.get(key) for key in HEADERS} if response else None,
                              "networkError": failure.get("errorText"), "cors": failure.get("corsErrorStatus"),
                              "js": js}), flush=True)
        browser.close()


if __name__ == "__main__":
    main()
