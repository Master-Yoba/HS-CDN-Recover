"""Download a Windows or macOS Hearthstone client from Blizzard's CDN (Python 3.10+)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
from pathlib import Path, PureWindowsPath
import os
import ntpath
import shutil
import struct
import tempfile
import json
import re
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import time
import zlib

from itertools import islice

BUILD = "58d0dca4d0a68f26f0d651bac5fe39e9"
CDN = "95c271b1b526686cfbc88e825cb7e85a"
HOSTS = ("us.cdn.blizzard.com", "eu.cdn.blizzard.com", "level3.ssl.blizzard.com")
PIN = "37.0.0.254477"
LANGUAGES = {"enUS": "English", "deDE": "German", "esES": "Spanish (Spain)",
             "esMX": "Spanish (Mexico)", "frFR": "French", "itIT": "Italian",
             "jaJP": "Japanese", "koKR": "Korean", "plPL": "Polish", "ptBR": "Portuguese (Brazil)",
             "ruRU": "Russian", "thTH": "Thai", "zhCN": "Chinese (Simplified)", "zhTW": "Chinese (Traditional)"}


class Missing(Exception):
    """Object absent from both regional CDNs."""


class LookupFailure(Exception):
    """Could not establish availability."""


class OutputFolderError(ValueError):
    pass


class SpaceError(ValueError):
    pass


class LanguageError(ValueError):
    pass


def fetch(kind, key, span=None, required_end=0):
    if not re.fullmatch(r"[a-f0-9]{32}(?:\.index)?", key):
        raise ValueError(f"invalid CDN key {key!r}")
    errors = []
    absent = set()
    for attempt in range(2):
        for host in HOSTS:
            if host in absent:
                continue
            url = f"https://{host}/tpr/hs/{kind}/{key[:2]}/{key[2:4]}/{key}"
            headers = {"Accept-Encoding": "identity"}
            if span:
                start, size = span
                end = start + size - 1
                headers["Range"] = f"bytes={start}-{end}"
            try:
                with urlopen(Request(url, headers=headers), timeout=30) as response:
                    if span:
                        cr = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                        if response.status != 206 or not cr or tuple(map(int, cr.groups()[:2])) != (start, end):
                            raise ValueError(f"{host} returned an invalid byte range")
                        if int(cr[3]) < required_end:
                            raise ValueError(f"{host} returned a truncated archive")
                    data = response.read()
                    if span and len(data) != size:
                        raise ValueError("truncated range")
                    return data
            except HTTPError as exc:
                exc.close()
                errors.append(f"{host}: HTTP {exc.code}")
                if exc.code in (404, 410):
                    absent.add(host)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                errors.append(f"{host}: {exc}")
        if all(host in absent for host in HOSTS[:2]):
            break
        if not attempt:
            time.sleep(.5)
    reason = "; ".join(dict.fromkeys(errors))
    if all(host in absent for host in HOSTS[:2]):
        raise Missing(f"{kind}/{key} ({reason})")
    raise LookupFailure(f"Could not read {kind}/{key}. Check your network and retry. {reason}")


def catalog(endpoint, **params):
    url = f"https://blizztrack.com/api/manifest/hsb/{endpoint}?{urlencode(params)}"
    try:
        with urlopen(Request(url, headers={"User-Agent": "SoloStone-Client-Downloader/1.0", "Accept": "application/json"}), timeout=20) as response:
            return json.load(response)["result"]
    except (OSError, ValueError, KeyError) as exc:
        raise LookupFailure(f"BlizzTrack version lookup failed. Retry later. {exc}") from exc


def us_record(seq=None):
    rows = catalog("versions", **({"seqn": seq} if seq else {}))["data"]
    for row in rows:
        if row["region"] == "us":
            return row
    raise LookupFailure("The version catalog did not return a US desktop record.")


def noop(*args):
    pass


def resolve(version, *, checkpoint=noop, log=print):
    if version == PIN:
        return BUILD, CDN
    log(f"Looking up exact desktop version {version} in BlizzTrack...", flush=True)
    latest = us_record()
    if latest["version_name"] == version:
        return latest["build_config"], latest["cdn_config"]
    # Pages are newest first. Locate the likely page by version, then fall
    # back to the full catalog for rollbacks and temporarily promoted builds.
    pages = {}
    records = {}
    def history(page):
        checkpoint()
        if page not in pages:
            pages[page] = catalog("seqn", file="versions", page=page)
        return pages[page]
    def record(seq):
        checkpoint()
        if seq not in records:
            records[seq] = us_record(seq)
        return records[seq]
    first = history(1)
    count = (first["total"] + first["per_page"] - 1) // first["per_page"]
    target = tuple(map(int, version.split(".")))
    low, high = 1, count
    while low <= high:
        middle = (low + high) // 2
        rows = history(middle)["results"]
        if not rows:
            high = middle - 1
            continue
        row = record(rows[0]["seqn"])
        if row["version_name"] == version:
            return row["build_config"], row["cdn_config"]
        if tuple(map(int, row["version_name"].split("."))) > target:
            low = middle + 1
        else:
            high = middle - 1
    for i, page in enumerate(sorted(range(1, count + 1), key=lambda p: abs(p - max(1, high)))):
        if i and i % 5 == 0:
            log(f"Checked {i} of {count} history pages...", flush=True)
        for row in history(page)["results"]:
            candidate = record(row["seqn"])
            if candidate["version_name"] == version:
                return candidate["build_config"], candidate["cdn_config"]
    raise LookupFailure(f"Version {version} was not found in the US desktop catalog. Check the full version, including any hotfix suffix.")


def checked(data, key):
    if hashlib.md5(data).hexdigest() != key:
        raise ValueError(f"content hash mismatch for {key}")
    return data


def config(key):
    data = checked(fetch("config", key), key)
    return dict(line.split(" = ", 1) for line in data.decode().splitlines() if " = " in line)


def decode(data, key):
    if data[:4] != b"BLTE":
        raise ValueError("missing BLTE header")
    header = int.from_bytes(data[4:8], "big")
    checked(data[:header] if header else data, key)
    def unpack(chunk):
        if chunk[:1] == b"N":
            return chunk[1:]
        if chunk[:1] == b"Z":
            return zlib.decompress(chunk[1:])
        if chunk[:1] == b"F":
            nested = chunk[1:]
            length = int.from_bytes(nested[4:8], "big")
            return decode(nested, hashlib.md5(nested[:length] if length else nested).hexdigest())
        raise ValueError(f"unsupported BLTE mode {chunk[:1]!r}")
    if not header:
        return unpack(data[8:])
    count = int.from_bytes(data[9:12], "big")
    if header != 12 + count * 24:
        raise ValueError("invalid BLTE table")
    output = bytearray()
    pos = header
    for i in range(count):
        size, raw, digest = struct.unpack_from(">II16s", data, 12 + i * 24)
        chunk = checked(data[pos:pos+size], digest.hex())
        block = unpack(chunk)
        if len(block) != raw:
            raise ValueError("invalid decoded size")
        output.extend(block)
        pos += size
    if pos != len(data):
        raise ValueError("invalid BLTE size")
    return output


def metadata(pair):
    content, encoded = pair.split()
    return checked(decode(fetch("data", encoded), encoded), content)


def install(data, select, platform='windows'):
    if data[:4] != b"IN\x01\x10":
        raise ValueError("unsupported install manifest")
    groups, count = struct.unpack_from(">HI", data, 4)
    masks = {}
    pos = 10
    width = (count + 7) // 8
    for _ in range(groups):
        end = data.index(0, pos)
        masks[data[pos:end].decode()] = data[end+3:end+3+width]
        pos = end + 3 + width
    offered = [locale for locale in LANGUAGES if locale in masks]
    selected = select(offered)
    tag = "OSX" if platform == "macos" else "Windows"
    if tag not in masks:
        raise ValueError(f"No {platform} client in this manifest")
    paths = {}
    for i in range(count):
        end = data.index(0, pos)
        name = data[pos:end].decode().replace("\\", "/")
        key = data[end+1:end+17].hex()
        size = struct.unpack_from(">I", data, end+17)[0]
        pos = end + 21
        def tagged(tag):
            return masks[tag][i//8] & (128 >> (i % 8))
        if not tagged(tag) or not tagged("US") or not any(tagged(tag) for tag in selected):
            continue
        if "Development" in masks and tagged("Development") and not tagged("Production"):
            continue
        path = PureWindowsPath(name)
        reserved = ntpath.isreserved(name) if hasattr(ntpath, "isreserved") else path.is_reserved()
        if path.anchor or ".." in path.parts or ":" in name or reserved:
            raise ValueError(f"invalid manifest path {name}")
        if name in paths and paths[name] != (key, size):
            raise ValueError(f"ambiguous manifest path {name}")
        paths[name] = (key, size)
    required = ("Hearthstone.app/Contents/MacOS/Hearthstone", "Hearthstone.app/Contents/Info.plist",
                "Data/OSX/dbf.unity3d") if platform == "macos" else ("Hearthstone.exe", "Data/Win/dbf.unity3d")
    for name in required:
        if name not in paths:
            raise ValueError(f"Incomplete {platform} client selection: missing {name}")
    for locale in selected:
        if f"Strings/{locale}/GLOBAL.txt" not in paths:
            raise LanguageError(f"missing {platform} strings for {locale} in this build")
    return paths, selected


def encoding(data):
    if data[:5] != b"EN\x01\x10\x10":
        raise ValueError("unsupported encoding manifest")
    block = struct.unpack_from(">H", data, 5)[0] * 1024
    pages = struct.unpack_from(">I", data, 9)[0]
    start = 22 + struct.unpack_from(">I", data, 18)[0] + pages*32
    result = {}
    for page in range(pages):
        pos = start + page*block
        end = pos + block
        while pos+6 <= end and data[pos]:
            count = data[pos]
            result[data[pos+6:pos+22].hex()] = data[pos+22:pos+38].hex()
            pos += 22 + 16*count
    return result


def archive_index(key):
    data = fetch("data", key+".index")
    # Each 4096-byte page has up to 170 (EKey, size, offset) records.
    pages, remainder = divmod(len(data)-28, 4096+24)
    if remainder or data[-17:-12] != bytes([4,4,4,16,8]):
        raise ValueError(f"unsupported CDN index layout {key}: {data[-28:].hex()}")
    items = {}
    for page in range(pages):
        start = page*4096
        for pos in range(start, start+4080, 24):
            encoded, size, offset = struct.unpack_from(">16sII", data, pos)
            if not any(encoded):
                break
            items[encoded.hex()] = (key, (offset, size))
    return items


def matches(path, key, size):
    if not path.is_file() or path.stat().st_size != size:
        return False
    hasher = hashlib.md5()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024*1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest() == key


def choose(offered, value):
    interactive = value is None
    if interactive:
        print("Choose client languages (English base files are always included):")
        for i, code in enumerate(offered, 1):
            print(f"  {i:2}. {LANGUAGES[code]} ({code})")
    tokens = {code.lower(): code for code in offered}
    tokens.update({str(i): code for i, code in enumerate(offered, 1)})
    while True:
        if interactive:
            value = input("Enter numbers or codes separated by commas, or all: ")
        words = re.split(r"[,\s]+", value.strip().lower())
        if words == ["all"]:
            return offered
        if all(word in tokens for word in words):
            return list(dict.fromkeys(["enUS", *(tokens[word] for word in words)]))
        message = "Choose one or more of " + ", ".join(offered) + ", or all."
        if not interactive:
            raise LanguageError(message)
        print(message)


def batched_results(pool, function, items, checkpoint=noop):
    def execute(item):
        checkpoint()
        return function(item)

    items = iter(items)
    while batch := list(islice(items, 64)):
        yield from pool.map(execute, batch)


def make_routes(pool, keys, paths, cdn_key, historic, *, checkpoint=noop, log=print, report=noop):
    archive_keys = []
    incomplete = False
    def add_config(key):
        nonlocal incomplete
        try:
            archive_keys.extend(config(key)["archives"].split())
        except Missing:
            incomplete = True
    add_config(cdn_key)
    if historic:
        try:
            current_key = us_record()["cdn_config"]
            if current_key != cdn_key:
                add_config(current_key)
        except LookupFailure as exc:
            log(f"Additional current archive lookup skipped: {exc}")
            incomplete = True
    def load_index(key):
        try:
            return archive_index(key)
        except Missing:
            return None
    wanted = {keys[h]: name for name, (h, _) in paths.items()}
    candidates = {}
    for index in batched_results(pool, load_index, dict.fromkeys(archive_keys), checkpoint):
        if index is None:
            incomplete = True
            continue
        for encoded in wanted.keys() & index.keys():
            candidates.setdefault(encoded, []).append(index[encoded])
    # A range from the last required object also checks the archive's total
    # length covers every earlier referenced extent. Loose objects are individual.
    extents = {}
    for locations in candidates.values():
        for archive, (offset, size) in locations:
            if archive not in extents or offset + size > sum(extents[archive]):
                extents[archive] = offset, size
    def available_archive(item):
        archive, (offset, size) = item
        try:
            return fetch("data", archive, (offset, 4), offset + size) == b"BLTE"
        except Missing:
            return False
    live = {key for key, ok in zip(extents, batched_results(pool, available_archive, extents.items(), checkpoint)) if ok}
    routes = {}
    for encoded, locations in candidates.items():
        for archive, span in locations:
            if archive in live:
                routes[encoded] = archive, span
                break
    loose = wanted.keys() - routes.keys()
    log(f"Checking {len(live)} reachable archives and {len(loose)} individual objects...", flush=True)
    def probe(encoded):
        try:
            if fetch("data", encoded, (0, 4)) != b"BLTE":
                raise ValueError("unexpected file header")
        except Missing as exc:
            if incomplete:
                raise LookupFailure(f"Could not locate {wanted[encoded]}. An archive index or configuration is missing, and Blizzard does not serve the loose file.") from exc
            raise Missing(f"{wanted[encoded]} ({encoded}) is missing from the checked CDN routes.") from exc
    for i, _ in enumerate(batched_results(pool, probe, loose, checkpoint), 1):
        if i % 25 == 0 or i == len(loose):
            report("probe", i, len(loose))
        if i % 250 == 0:
            log(f"Checked {i:,}/{len(loose):,} individual objects", flush=True)
    return routes


def mac_bundle_permissions(file, name):
    """The install manifest carries contents, but no Unix permission bits."""
    if os.name != "posix" or ".app/" not in name:
        return
    with file.open("rb") as handle:
        magic = handle.read(4)
    macho = {"feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe", "bebafeca",
             "cafebabf", "bfbafeca"}
    if "/Contents/MacOS/" in name or magic.hex() in macho or magic.startswith(b"#!"):
        mode = file.stat().st_mode
        if not mode & 0o100:
            file.chmod(mode | 0o100)


def main(argv=None, *, checkpoint=noop, report=noop, log=print):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, help="empty or resumable directory (default: ~/HearthstoneClients/VERSION)")
    parser.add_argument("--platform", choices=("windows", "macos"),
                        default="macos" if sys.platform == "darwin" else "windows",
                        help="client to download (defaults to macOS on a Mac, Windows elsewhere)")
    parser.add_argument("--version", default=PIN, help=f"exact US desktop version (default: {PIN})")
    parser.add_argument("--languages", help="comma-separated locale codes or all; prompts when omitted")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check the selected download without writing a client")
    mode.add_argument("--list", action="store_true", help="list selected files and sizes")
    parser.add_argument("--reuse", type=Path, help="copy matching files from an existing client")
    parser.add_argument("--jobs", type=int, choices=range(1,17), default=8, metavar="1..16")
    args = parser.parse_args(argv)
    version = args.version
    if not re.fullmatch(r"\d+(?:\.\d+){3,4}", version):
        parser.error("use the full numeric version, for example 37.0.0.254477")
    checkpoint()
    report("metadata")
    build_key, cdn_key = resolve(version, checkpoint=checkpoint, log=log)
    checkpoint()
    log(f"Reading Blizzard's {args.platform} install manifest for {version}...", flush=True)
    try:
        build = config(build_key)
        manifest = metadata(build["install"])
    except Missing as exc:
        raise Missing(f"{version}: Blizzard no longer serves the required build or install metadata. {exc}") from exc
    checkpoint()
    paths, languages = install(manifest, lambda offered: choose(offered, args.languages), args.platform)
    total = sum(size for _, size in paths.values())
    log(f"{version} | {', '.join(languages)} | {len(paths):,} files | {total / 1024**3:.2f} GiB", flush=True)
    if args.list:
        for name, (_, size) in paths.items():
            log(f"{size:12d} {name}")
        return
    base = Path.home() / "HearthstoneClients"
    if args.platform == "macos":
        base /= "macos"
    root = (args.output or base / version).resolve()
    identity = f"macos:{build_key}" if args.platform == "macos" else build_key
    marker = root / ".solostone-download"
    legacy = root / ".recovery-254477-enUS"
    def validate_output():
        if marker.is_file() and not marker.is_symlink() and marker.read_text() == identity:
            return
        if args.platform == "windows" and version == PIN and legacy.is_file() and not marker.exists():
            return
        if root.exists() and any(root.iterdir()):
            raise OutputFolderError(f"Choose an empty output folder or resume the same platform and build. Folder: {root}")
    if not args.check:
        validate_output()
    try:
        keys = encoding(metadata(build["encoding"]))
    except Missing as exc:
        raise Missing(f"{version}: the encoding table is missing from Blizzard's CDN. {exc}") from exc
    checkpoint()
    report("preflight")
    log("Checking availability on Blizzard's CDN...", flush=True)
    with ThreadPoolExecutor(args.jobs) as pool:
        archives = make_routes(pool, keys, paths, cdn_key, version != PIN, checkpoint=checkpoint, log=log, report=report)
        checkpoint()
        log("Available: CDN routes cover every selected file. Full hashes are verified during download.", flush=True)
        if args.check:
            return
        report("prepare")
        root.mkdir(exist_ok=True, parents=True)
        validate_output()
        if not marker.exists():
            try:
                with marker.open("x") as handle:
                    handle.write(identity)
            except FileExistsError:
                validate_output()
        needed = 0
        for name, (_, size) in paths.items():
            checkpoint()
            target = root / name
            if not target.resolve().is_relative_to(root) or target.is_symlink():
                raise ValueError(f"path escapes output: {name}")
            if not target.is_file() or target.stat().st_size != size:
                needed += size
        if shutil.disk_usage(root).free < needed:
            raise SpaceError(f"Insufficient space at {root}. Allow {needed / 1024**3:.2f} GiB for remaining files.")
        for directory in sorted({(root / name).parent for name in paths}):
            directory.mkdir(parents=True, exist_ok=True)
        log(f"Downloading to {root}. Rerun with the same folder to resume.", flush=True)
        report("transfer", 0, len(paths))
        def recover(entry):
            name, (key, size) = entry
            target = root / name
            if target.is_symlink():
                raise ValueError(f"path escapes output: {name}")
            if matches(target, key, size):
                if args.platform == "macos":
                    mac_bundle_permissions(target, name)
                return
            source = args.reuse / name if args.reuse else None

            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
                temp = Path(file.name)
            try:
                if source and matches(source, key, size):
                    shutil.copyfile(source, temp)
                    if not matches(temp, key, size):
                        raise ValueError(f"source changed: {name}")
                else:
                    encoded = keys[key]
                    if encoded in archives:
                        archive, span = archives[encoded]
                        blob = fetch("data", archive, span)
                    else:
                        blob = fetch("data", encoded)
                    decoded = checked(decode(blob, encoded), key)
                    if len(decoded) != size:
                        raise ValueError(f"size mismatch: {name}")
                    temp.write_bytes(decoded)
                if args.platform == "macos":
                    mac_bundle_permissions(temp, name)
                checkpoint()
                os.replace(temp, target)
            except (OSError, ValueError, Missing, LookupFailure, zlib.error, http.client.HTTPException) as exc:
                raise ValueError(f"{name}: {exc}. Rerun with the same folder to resume.") from exc
            finally:
                temp.unlink(missing_ok=True)
        for i, _ in enumerate(batched_results(pool, recover, paths.items(), checkpoint), 1):
            if i % 10 == 0 or i == len(paths):
                report("transfer", i, len(paths))
            if i % 250 == 0:
                log(f"{i}/{len(paths)}", flush=True)
    checkpoint()
    if args.platform == "macos":
        log(f"Verified {len(paths):,} files. Mac application: {root / 'Hearthstone.app'}")
        return
    log(f"Verified {len(paths):,} files. In SoloStone Setup, choose this Hearthstone folder:\n{root}")


def run():
    try:
        main()
    except Missing as exc:
        sys.exit(f"Download unavailable on the checked Blizzard CDNs: {exc}")
    except LookupFailure as exc:
        sys.exit(f"Availability undetermined: {exc}")
    except (OSError, ValueError, KeyError, IndexError, struct.error, zlib.error, http.client.HTTPException) as exc:
        sys.exit(f"Could not complete the request: {exc}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("Stopped. To resume, rerun with the same version, languages and folder. For unattended use, pass --languages.")


if __name__ == "__main__":
    run()
