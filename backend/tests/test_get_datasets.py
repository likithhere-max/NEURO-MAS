"""The dataset downloader's integrity checks, with a fake publisher (no network)."""
import hashlib
import io
import json
import zipfile

import pytest

from scripts import get_datasets as G


def _zip(**members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)
    return buf.getvalue()


def _publisher(files):
    def download(url, target):
        target.write_bytes(files[url])
    return download


def test_uci_zip_is_extracted_and_recorded(tmp_path):
    url = G.DATASETS["uci-174"][1]
    r = G.fetch("uci-174", cache=tmp_path, download=_publisher({url: _zip(**{"parkinsons.data": "a,b\n"})}))
    assert not r["publisher_checksums_verified"]
    saved = json.loads((tmp_path / "uci-174" / "checks.json").read_text())
    assert [f["path"] for f in saved["files"]] == ["download.zip", "files/parkinsons.data"]


def test_local_zip_is_accepted_and_labelled(tmp_path):
    (tmp_path / "parkinsons+telemonitoring.zip").write_bytes(_zip(**{"x.data": "1"}))
    r = G.fetch("uci-189", cache=tmp_path / "cache", zip_dir=tmp_path)
    assert r["from_local_zip"]


def test_zip_that_escapes_the_folder_is_refused(tmp_path):
    url = G.DATASETS["uci-174"][1]
    with pytest.raises(G.CheckFailed, match="unsafe path"):
        G.fetch("uci-174", cache=tmp_path, download=_publisher({url: _zip(**{"../../evil": "x"})}))
    assert not (tmp_path / "evil").exists()


@pytest.mark.parametrize("listed,served,ok", [(b"data", b"data", True), (b"data", b"changed", False)])
def test_physionet_files_must_match_published_checksums(tmp_path, listed, served, ok):
    base = G.DATASETS["physionet-gaitndd"][1]
    files = {base + "SHA256SUMS.txt": f"{hashlib.sha256(listed).hexdigest()} a.ts\n".encode(), base + "a.ts": served}
    if ok:
        assert G.fetch("physionet-gaitndd", cache=tmp_path, download=_publisher(files))["publisher_checksums_verified"]
    else:
        with pytest.raises(G.CheckFailed, match="mismatch"):
            G.fetch("physionet-gaitndd", cache=tmp_path, download=_publisher(files))
        assert not (tmp_path / "physionet-gaitndd" / "files" / "a.ts").exists()
