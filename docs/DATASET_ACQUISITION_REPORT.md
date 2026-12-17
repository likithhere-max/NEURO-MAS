# Dataset acquisition report (2026-12-12)

**Acquired: none. No dataset file exists on this computer or the build machine, and no integrity check has run on one.**

## Blocker
The build machine's network settings refuse archive.ics.uci.edu and physionet.org, and the PhysioNet cloud-storage
copies. No unofficial mirror was used and no synthetic file stands in for a real dataset.

## Get them (on a computer that can reach the publishers)
```
cd backend
python scripts/get_datasets.py all-small
```
or download the UCI zips in a browser and add `--zip-dir <folder>`. PhysioNet files are checked against the
publisher's SHA-256 list. UCI publishes no checksums. The script's own tests use a fake publisher: it has not yet
downloaded from the real sites.

## Candidates (facts from the publishers' pages, read 2026-12-12; not verified against files)
| Dataset | Licence | People | Content and labels | Matches app input? | Use |
|---|---|---|---|---|---|
| UCI 174 Parkinsons | CC BY 4.0 | 31 (23 PD) | 195 voice rows, 22 MDVP measures; PD/healthy | No: app voice values differ | research only; 8 healthy people |
| UCI 189 Telemonitoring | CC BY 4.0 | 42, all PD | 5875 voice rows; interpolated UPDRS | No | research only; no healthy people |
| UCI 470 PD speech | CC BY 4.0 | 252 (188 PD, 64 control) | 756 rows, 754 features, 3 per person | No | research only |
| UCI 732 DARWIN | CC BY 4.0 | 174 (split not on page) | 451 handwriting features; Alzheimer/healthy | No | research only |
| UCI 395 PD spirals | CC BY 4.0 | 77 (62 PD, 15 healthy) | pen spirals on a Wacom tablet | **Possibly**: points can feed the app's spiral measures | best small candidate; needs an adapter and a device-difference study |
| PhysioNet PADS 1.0.0 | **CC BY-NC-SA 4.0** (no commercial use) | 469 (PD, other disorders, healthy) | wrist accelerometer and gyroscope, 100 Hz, movement tasks | **Possibly**: acceleration can feed tremor measures | research only; watch on wrist is not phone in hand |
| PhysioNet gaitndd 1.0.0 | ODC-By 1.0 | 64 (PD 15, HD 20, ALS 13, control 16) | foot-switch stride series | No | research only |
| PhysioNet gaitpdb 1.0.0 | ODC-By 1.0 | 166 (93 PD, 73 control) | foot force sensors, 100 Hz | No | not suitable for phone gait |
| UCI 245 Daphnet | CC BY 4.0 | PD with freezing (count not checked) | ankle, thigh, trunk accelerometers | No freezing detector in the app | not used |

## Checks still to do once files exist
Row and subject counts against the table; missing values; class balance; age and sex where given; one person never in
two partitions; for UCI 174 and 189, `python -m ml.validation.phase4a authenticate` against the shipped demo models.

## Typed symptoms
A web search found no openly licensed, diagnosis-labelled set of patient-typed neurological symptoms that fits the
app. (Research corpora exist for other tasks.) The diagnosis model stays **blocked** until a clinic provides labelled,
consented visits.

## Modalities with no suitable public data
Phone voice recordings, phone gait, and outcome labels for risk, deterioration and medication response need your own
ethically approved collection.

## Synthetic data (added 2026-12-13)
Generated, not acquired: see `SYNTHETIC_DATA_GENERATION_REPORT.md`. It is kept apart from real data
(`data/synthetic/`), marked `data_kind: synthetic`, and the real-model loader still refuses it. The public
datasets above remain **not acquired**.
