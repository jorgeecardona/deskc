---
title: JSON Lines files open as tables (DK-10)
status: done
area: core
owner: null
filed: 2026-12-16
needs:
  - DK-10
scope: S
verify: test
---

Serves DK-10. Jorge, 2026-12-16: "jsonl can be tables as well".

## Result

- `.jsonl` and `.ndjson` files of a `deskc.toml` space open in the same table view as CSV.
- A line that is not a JSON object is left out. The page says how many and the first line number.
- The limits are those of CSV: 5 MB, 2,000 rows drawn.
- The reader is `read_lines` in `src/deskc/spreadsheet.py`. Tests are in `tests/test_jsonl.py`.

## Not done

Parquet, Feather and Arrow. Jorge, 2026-12-16: "no parquet then". So no new dependency.
