# REC-06 regression runs, re-executed under REC-08 Phase K

Phase K changed `companion/quick_insert.py`, `companion/insertion.py` and
`companion/workflow.py`, so REC-06's two runtime journeys were re-executed to
show that nothing they verified was lost.

| Run | Result |
|---|---|
| `verify_desktop_journey.py` | 48 of 48 steps passed |
| `verify_companion_security.py` | 11 of 11 steps passed |

The journals and the panel screenshot from those re-runs are the files beside
this note.

REC-06's own evidence directory holds the evidence accepted with REC-06 and is
unchanged. The first Phase K regression run wrote over it, because both
scripts write to a fixed path; that was caught, the accepted files were
restored from `a83bbd8`, and the re-run output was filed here instead. It is
the same mistake F-EVD-001 recorded in REC-05, and the reason REC-05's browser
journey grew an `--evidence-dir` flag. These two scripts do not have one; they
are left as they were accepted, and the copy is done by hand.
