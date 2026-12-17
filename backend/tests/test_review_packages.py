"""The review packages must describe the rules that are actually running."""
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_review_packages_match_the_code():
    got = subprocess.run([sys.executable, "scripts/build_review_packages.py", "--check"], cwd=BACKEND,
                         capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr


def test_no_package_claims_approval():
    for name in ("CLINICIAN_REVIEW.md", "PHARMACIST_REVIEW.md"):
        assert "Status: NOT REVIEWED" in (BACKEND.parent / "docs" / "review" / name).read_text(encoding="utf-8")
