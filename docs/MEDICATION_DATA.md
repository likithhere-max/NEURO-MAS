# Medicine data you can supply

The project ships no dose limits and only a short list of brand names. Do not fill these files from memory or from a
chatbot: copy them from a named source and have a doctor or pharmacist check them. After editing, run
`python -m scripts.check_medication_files` in `backend`.

No finding never means a medicine is safe.

## Daily dose limits (`DOSE_REFERENCE_PATH`)
```json
{"version": "<your version>", "reviewed_at": "YYYY-MM-DD", "max_age_days": 365,
 "entries": [{"ingredient": "<generic name>", "max_daily_mg": <number from your source>,
              "source": "<book or label, edition>", "reviewed_by": "<name and qualification>"}]}
```
Adults only. Without `version` and `reviewed_at`, or when older than `max_age_days` (at most 730), the file can still
report "above reference" but never "within reference". Entries without `source` and `reviewed_by` are ignored.

## Brand names (`MEDICATION_NAMES_PATH`)
```json
{"version": "<your version>", "source": "<where it came from>", "reviewed_by": "<name>",
 "brands": {"<brand>": ["<ingredient>", "<second ingredient if a combination>"]}}
```
Brands change their contents: check against the strip in hand.

## Interaction database (`DDI_SNAPSHOT_PATH`)
Format in `app/services/ddi.py` (`SnapshotSource`). It is treated as complete for a pair only if it gives `version`,
`retrieved_at` and `max_age_days` and says `exhaustive_pairs: true`.
