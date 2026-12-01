# Example data

These two files are **invented**. They are not measurements from X.

範例資料，不是從 X 量到的數字。`example_data: true` is stamped on the files and on every snapshot they produce. A live run will not use these snapshots as the week-over-week baseline.

| File | Window (Asia/Taipei) |
| --- | --- |
| `raw_previous.yaml` | 2026-11-17 21:00 → 2026-11-24 21:00 |
| `raw_current.yaml` | 2026-11-24 21:00 → 2026-12-01 21:00 |

`raw_current.yaml` includes one repost and one post from before the window. Both must disappear from the snapshot. That is the data rule, checked by the tests.

The shape of these files is the raw bundle that `fetch` writes from the X API. Compute only reads this shape.
