"""SYNTHETIC test reports -- invented people and values, for software testing only. Never clinical evidence.
Usage: python scripts/make_synthetic_reports.py [out_dir]"""
from __future__ import annotations

import io
import sys
from pathlib import Path

BANNER = "SYNTHETIC TEST DATA - NOT A REAL PATIENT"

NORMAL = [
    "Patient: Test Person A", "Age/Sex: 62 / Female", "Age: 62", "Sex: Female", "Report Date: 14/11/2026", "",
    "Hemoglobin 13.1 g/dL 12.0 - 15.5", "Vitamin B12 160 pg/mL 200 - 900", "TSH 2.1 uIU/mL 0.4 - 4.5",
    "Fasting Blood Sugar 6.9 mmol/L 3.9 - 5.5", "Serum Sodium 139 mEq/L 135 - 145",
    "Serum Creatinine 0.9 mg/dL 0.6 - 1.1", "Vitamin D (25-OH) 18 ng/mL 30 - 100",
    "Blood Pressure: 142/88 mmHg", "Pulse 76 bpm", "MoCA 24 /30", "",
    "Medications: Levodopa 100 mg, Metformin 500 mg", "", "Symptoms:", "- tremor in right hand at rest",
    "- morning stiffness",
]
EDGE = [
    "Age: 45", "Sex: Male", "Report Date: 02-10-2026", "",
    "Hemoglobin 131 g/L", "Serum Sodium 1390 mmol/L", "Potassium 4.1 mmol/L", "Potassium 5.9 mmol/L",
    "Calcium 9.4", "TSH 3.0 furlongs", "Patient was advised a low sodium diet for 2 years", "LDL Cholesterol 3.2 mmol/L <2.6",
]


def pdf_bytes(lines: list[str]) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, invariant=1)
    y = 800
    for line in [BANNER, ""] + lines:
        c.drawString(60, y, line)
        y -= 18
    c.save()
    return buf.getvalue()


def png_bytes(lines: list[str]) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("L", (1700, 120 + 52 * (len(lines) + 2)), 255)
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=34)
    for i, line in enumerate([BANNER, ""] + lines):
        d.text((80, 60 + i * 52), line, fill=0, font=font)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/synthetic")
    out.mkdir(parents=True, exist_ok=True)
    (out / "synthetic_report_normal.pdf").write_bytes(pdf_bytes(NORMAL))
    (out / "synthetic_report_edge_cases.pdf").write_bytes(pdf_bytes(EDGE))
    (out / "synthetic_report_scan.png").write_bytes(png_bytes(NORMAL))
    print(f"wrote 3 synthetic reports to {out}")
