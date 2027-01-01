# REC-07 regression runs, re-executed under REC-08 Phase L

Phase L changed the WIA adapter (a BMP-only device is now refused before any
page is fed) and exercised the mobile capture service, so REC-07's two
runtime journeys were re-run.

| Run | Result |
|---|---|
| `verify_scanner_journey.py` | 26 of 26 steps passed |
| `verify_mobile_journey.py` | 49 of 49 steps passed |

The journals from those re-runs are beside this note. REC-07's own evidence
directory is unchanged and still holds the evidence accepted with REC-07;
these scripts write to a fixed path, so the accepted files were restored from
`a83bbd8` after the runs (the same care F-EVD-001 asks for).

Neither run resolves any of REC-07's seven partial findings. They used no
physical scanner and no physical phone, which is what those findings are
about.
