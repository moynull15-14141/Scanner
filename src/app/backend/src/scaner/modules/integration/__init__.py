"""The shared service boundary for non-browser autofill consumers.

One boundary is reused by the browser extension, the native messaging host,
the Windows Desktop Companion, Quick Insert and PDF form filling, so the five
cannot drift into five different security postures.

Nothing here completes the browser extension or the desktop companion; those
remain REC-05 and REC-06. This is the prerequisite they share.
"""
