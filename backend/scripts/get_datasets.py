"""
Download published datasets from their OFFICIAL pages, on a computer that can reach them, and check them.

    python scripts/get_datasets.py list
    python scripts/get_datasets.py uci-174 uci-189          # or: all-small
    python scripts/get_datasets.py --zip-dir ..\\..\\datasets uci-174     # use a zip you downloaded yourself

Files go to ml/data/cache/<name>/ (git-ignored). Every run writes checks.json with the size and SHA-256 of each file.
PhysioNet publishes checksums and every file is verified against them. UCI publishes none, so the recorded hash only
detects later changes: it does not prove the file is genuine beyond coming from the publisher over HTTPS.
Read each licence first. PADS is non-commercial (CC BY-NC-SA 4.0).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.parse
import zipfile
from datetime import datetime, timezone
from pathlib import Path

CACHE = Path(__file__).resolve().parents[1] / "ml" / "data" / "cache"
UCI = "https://archive.ics.uci.edu/static/public/{}/{}.zip"
PHYSIONET = "https://physionet.org/files/{}/1.0.0/"

# name: (kind, url, licence, use)
DATASETS = {
    "uci-174": ("uci", UCI.format(174, "parkinsons"), "CC BY 4.0", "voice; research only (8 healthy people)"),
    "uci-189": ("uci", UCI.format(189, "parkinsons+telemonitoring"), "CC BY 4.0", "voice severity; research only"),
    "uci-470": ("uci", UCI.format(470, "parkinson+s+disease+classification"), "CC BY 4.0", "voice; its own features"),
    "uci-darwin": ("uci", UCI.format(732, "darwin"), "CC BY 4.0", "handwriting (Alzheimer's); its own features"),
    "uci-395-spiral": ("uci", UCI.format(395, "parkinson+disease+spiral+drawings+using+digitized+graphics+tablet"),
                       "CC BY 4.0", "pen spirals; candidate for the app's spiral features (no adapter yet)"),
    "physionet-gaitndd": ("physionet", PHYSIONET.format("gaitndd"), "ODC-By 1.0", "foot-switch gait; not phone data"),
    "physionet-pads": ("physionet", PHYSIONET.format("parkinsons-disease-smartwatch"), "CC BY-NC-SA 4.0",
                       "wrist accelerometer; candidate for tremor (735 MB; no adapter yet)"),
}
SMALL = ["uci-174", "uci-189", "uci-470", "uci-darwin", "uci-395-spiral", "physionet-gaitndd"]


class CheckFailed(Exception):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def http_download(url: str, target: Path) -> None:
    import httpx
    part = target.with_suffix(target.suffix + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        with open(part, "wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    part.replace(target)


def safe_extract(archive: Path, into: Path) -> None:
    """Unzip, refusing any member that would land outside the folder."""
    into = into.resolve()
    with zipfile.ZipFile(archive) as z:
        for member in z.namelist():
            if not (into / member).resolve().is_relative_to(into):
                raise CheckFailed(f"unsafe path inside the archive: {member!r}")
        z.extractall(into)


def fetch(name: str, cache: Path = CACHE, zip_dir: Path | None = None, download=http_download) -> dict:
    kind, url, licence, use = DATASETS[name]
    folder = cache / name
    folder.mkdir(parents=True, exist_ok=True)
    if kind == "uci":
        archive = folder / "download.zip"
        if zip_dir:
            local = Path(zip_dir) / urllib.parse.unquote(url.rsplit("/", 1)[1])
            if not local.exists():
                raise CheckFailed(f"{local} not found")
            shutil.copyfile(local, archive)
        else:
            download(url, archive)
        safe_extract(archive, folder / "files")
        files = [archive] + sorted(p for p in (folder / "files").rglob("*") if p.is_file())
        verified = False
    else:
        sums = folder / "SHA256SUMS.txt"
        download(url + "SHA256SUMS.txt", sums)
        files = []
        for line in sums.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            expected, rel = line.split(maxsplit=1)
            target = (folder / "files" / rel.strip()).resolve()
            if not target.is_relative_to((folder / "files").resolve()):
                raise CheckFailed(f"unsafe file name in the checksum list: {rel!r}")
            if not (target.exists() and sha256(target) == expected):
                target.parent.mkdir(parents=True, exist_ok=True)
                download(url + urllib.parse.quote(rel.strip()), target)
                if sha256(target) != expected:
                    target.unlink()
                    raise CheckFailed(f"checksum mismatch: {rel}")
            files.append(target)
        if not files:
            raise CheckFailed("the checksum list is empty")
        verified = True
    report = {"dataset": name, "source": url, "licence": licence, "use": use,
              "retrieved_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "publisher_checksums_verified": verified, "from_local_zip": bool(zip_dir and kind == "uci"),
              "files": [{"path": p.relative_to(folder).as_posix(), "bytes": p.stat().st_size, "sha256": sha256(p)}
                        for p in files]}
    (folder / "checks.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="+", choices=[*DATASETS, "list", "all-small"])
    ap.add_argument("--zip-dir", type=Path, help="folder holding UCI zips you downloaded yourself")
    a = ap.parse_args(argv)
    if "list" in a.names:
        for name, (_, url, licence, use) in DATASETS.items():
            print(f"{name:18} {licence:16} {use}\n{'':18} {url}")
        return 0
    failed = 0
    for name in (SMALL if "all-small" in a.names else a.names):
        try:
            r = fetch(name, zip_dir=a.zip_dir)
            print(f"OK   {name}: {len(r['files'])} files, publisher checksums "
                  f"{'verified' if r['publisher_checksums_verified'] else 'not published'}")
        except Exception as exc:  # report every dataset, then fail
            failed += 1
            print(f"FAIL {name}: {exc if isinstance(exc, CheckFailed) else type(exc).__name__}")
    print(f"Files are in {CACHE}. Next: python -m ml.readiness <pipeline> <file> (docs/DATA_READINESS.md)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
