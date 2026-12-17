"""Say whether your medicine files are usable:  python -m scripts.check_medication_files"""
from __future__ import annotations

import json

from app.core.config import get_settings
from app.services.ddi import SnapshotSource
from app.services.medication_files import dose_reference_info, supplied_brands


def main() -> int:
    s = get_settings()
    report = {"dose_reference": dose_reference_info(s.dose_reference_path),
              "brand_names": {"configured": bool(s.medication_names_path),
                              "usable_brands": len(supplied_brands(s.medication_names_path))}}
    if s.ddi_snapshot_path:
        source = SnapshotSource(s.ddi_snapshot_path)
        ok, why = source.availability()
        report["interaction_snapshot"] = {"usable": ok, "problem": why, "version": source.version,
                                          "retrieved_at": source.retrieved_at,
                                          "absence_can_be_relied_on": source.exhaustive_pairs}
    else:
        report["interaction_snapshot"] = {"usable": False, "problem": "not_configured"}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
