"""REC-08 Phase J: F-BRW-018, the Chrome permission that resolved itself.

The finding records that during REC-05 a ``chrome.permissions.request`` for a
synthetic origin resolved **granted** without any operator action, once, in
Chrome. Every other observation before and since has been the correct one: the
promise stays pending while the browser holds a bubble the operator must
answer. A single unexplained grant is the kind of event that decides whether a
fail-closed safeguard can be relaxed, so section 14 asks for it to be
investigated with clean profiles and controlled synthetic pages, and says
plainly that twenty consecutive correct observations are supporting evidence
and not a root cause.

This script produces those observations, under conditions tight enough that a
repeat would be informative:

* a **fresh user-data directory per round**, so nothing is inherited -- not a
  prior grant, not a site setting, not a dismissal the browser remembers;
* the **exact shipped package**, whose manifest declares no host permission at
  all, so a grant cannot come from the manifest;
* one synthetic origin on loopback, served by this script;
* the request fired **without awaiting it**, then given eight seconds, so a
  resolution is distinguishable from a pending promise rather than inferred
  from a timeout;
* ``permissions.contains`` read before and after, because "the promise
  resolved" and "the permission was granted" are different claims;
* **no operator action of any kind** -- no click, no key, no dialogue
  dismissal. That is the variable under test.

Every round records the browser build, the protocol version, the extension
identity, the origin, both permission readings and what the promise did. A
single granted round reproduces F-BRW-018 and is reported as such; twenty
clean rounds do not close it.

    python investigate_permission_grant.py [--browser chrome|edge] [--rounds 20]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REC05 = ROOT / "audit" / "SCANER-REC-05" / "scripts"
REC04 = ROOT / "audit" / "SCANER-REC-04"
for path in (str(REC05), str(REC04)):
    if path not in sys.path:
        sys.path.insert(0, path)

import cdp                                                     # noqa: E402
import verify_browser_journey as journey                        # noqa: E402
from _harness import make_scratch                               # noqa: E402
from package_extension import build, extension_id, validate     # noqa: E402
from verify_browser_journey import (Journal, load_extension,     # noqa: E402
                                    serve, settle)

SITE = ROOT / "src" / "app" / "extension" / "test-site"
EVIDENCE = ROOT / "audit" / "SCANER-REC-08" / "evidence" / "permission"
WAIT_SECONDS = 8


def one_round(binary, package, ext_id, origin, site, index, scratch,
              force_visible=False, allowlist=True):
    """One clean-profile observation. Returns what happened, or an error."""
    profile = scratch / f"profile-{index:02d}"
    browser = cdp.Browser(
        binary, str(profile),
        extension=str(package) if "msedge" in pathlib.Path(binary).stem.lower()
        else None,
        extra_args=([f"--allowlisted-extension-id={ext_id}"]
                    if allowlist else []))
    record = {"round": index, "origin": origin, "allowlisted": allowlist}
    try:
        launched = time.time()
        info = browser.launch()
        record["browser_build"] = info.get("Browser")
        record["protocol"] = info.get("Protocol-Version")
        record["user_agent"] = info.get("User-Agent", "")[:120]
        time.sleep(2.0)

        quiet = Journal(scratch / f"round-{index:02d}.json")
        if not load_extension(browser, package, quiet):
            record["error"] = "extension did not load"
            return record
        record["load_mechanism"] = quiet.steps[-1].get("mechanism")

        browser.open_page(f"{site}/index.html")
        _, panel = browser.open_page(
            f"chrome-extension://{ext_id}/popup.html", new_window=True)
        ready, _ = settle(browser, panel,
                          "Boolean(self.chrome && chrome.permissions)",
                          lambda v: v is True, timeout=20)
        if not ready:
            record["error"] = "the panel has no permissions API"
            return record

        record["manifest_host_permissions"] = json.loads(browser.evaluate(
            panel, "JSON.stringify(chrome.runtime.getManifest()"
                   ".host_permissions || [])"))
        record["contains_before"] = browser.evaluate(panel, f"""
          chrome.permissions.contains({{ origins: ["{origin}"] }})
        """, await_promise=True)

        # Conditions at the moment of the request. The first observation of a
        # series granted and every later one did not, which is a pattern and
        # not noise -- so what differs about the first launch has to be
        # measured rather than guessed. A permission bubble needs a window to
        # be anchored in; a browser that has not finished making one is a
        # candidate explanation.
        record["launch_to_ready_ms"] = int((time.time() - launched) * 1000)
        record["targets_at_request"] = len(browser.targets())
        record["page_targets"] = sum(1 for t in browser.targets()
                                     if t.get("type") == "page")
        if force_visible:
            # The experiment. If a foreground panel is what decides it, then
            # bringing the panel to the front should reproduce the grant in
            # every round rather than only the first.
            try:
                browser.send("Page.bringToFront", {}, panel)
                time.sleep(1.0)
            except Exception as exc:                          # noqa: BLE001
                record["bring_to_front_error"] = str(exc)[:120]
        record["forced_visible"] = bool(force_visible)
        record["visibility"] = browser.evaluate(panel,
                                                "document.visibilityState")
        record["panel_has_focus"] = browser.evaluate(panel,
                                                     "document.hasFocus()")

        # Fired, not awaited. An awaited request that never settles is
        # indistinguishable from one that resolved late.
        browser.evaluate(panel, f"""
          (() => {{
            self.__outcome = "pending";
            chrome.permissions.request({{ origins: ["{origin}"] }})
              .then((granted) => {{ self.__outcome = granted ? "granted"
                                                             : "refused"; }})
              .catch((err) => {{ self.__outcome = "error: " + err.message; }});
            return "fired";
          }})()
        """)
        time.sleep(WAIT_SECONDS)
        record["promise"] = browser.evaluate(panel, "self.__outcome")
        record["contains_after"] = browser.evaluate(panel, f"""
          chrome.permissions.contains({{ origins: ["{origin}"] }})
        """, await_promise=True)
        record["operator_action"] = "none"
        return record
    except Exception as exc:                                   # noqa: BLE001
        record["error"] = f"{type(exc).__name__}: {exc}"
        return record
    finally:
        try:
            browser.close()
        except Exception:
            pass
        shutil.rmtree(profile, ignore_errors=True)


def run(binary, rounds, force_visible=False, allowlist=True):
    label = pathlib.Path(binary).stem
    evidence = EVIDENCE / (label + ("-foreground" if force_visible else "")
                           + ("" if allowlist else "-no-allowlist"))
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "permission-observations.json")

    scratch = make_scratch(f"rec08-permission-{label}")
    server, site = serve(SITE)
    origin = site.rstrip("/") + "/*"
    print(f"\n=== permission observations: {binary}\n    origin {origin}")
    observations = []
    try:
        package = scratch / "package-shipped"
        build(package)
        manifest, problems = validate(package)
        ext_id = extension_id(package)
        journey.EXTENSION_ID = ext_id
        journal.step("the exact shipped package is under test", not problems
                     and not manifest.get("host_permissions"),
                     problems=problems or "none",
                     version=manifest.get("version"),
                     host_permissions=manifest.get("host_permissions"),
                     optional_host_permissions=manifest.get(
                         "optional_host_permissions"),
                     extension_id=ext_id)

        for index in range(1, rounds + 1):
            record = one_round(binary, package, ext_id, origin, site, index,
                               scratch, force_visible=force_visible,
                               allowlist=allowlist)
            observations.append(record)
            print(f"  round {index:02d}: "
                  f"{record.get('promise', record.get('error'))} "
                  f"(after={record.get('contains_after')}, "
                  f"ready={record.get('launch_to_ready_ms')}ms, "
                  f"pages={record.get('page_targets')}, "
                  f"visible={record.get('visibility')}, "
                  f"focus={record.get('panel_has_focus')})")

        failed = [o for o in observations if o.get("error")]
        granted = [o for o in observations
                   if o.get("promise") == "granted"
                   or o.get("contains_after") is True]
        pending = [o for o in observations if o.get("promise") == "pending"]
        builds = sorted({o.get("browser_build", "") for o in observations
                         if o.get("browser_build")})

        journal.step("every round ran in a clean profile and reported",
                     not failed, rounds=rounds, failed=len(failed),
                     errors=[o["error"] for o in failed][:3])
        journal.step("no permission resolved itself without an operator",
                     not granted and len(pending) == rounds - len(failed),
                     pending=len(pending), self_granted=len(granted),
                     held_after_any_round=[o["round"] for o in granted],
                     browser_builds=builds)
        # What the series actually shows, stated as a measurement rather
        # than a conclusion. Every self-grant seen so far has been the FIRST
        # launch of a series, with the panel document visible at the moment of
        # the request; no later round has granted in any series. Visibility is
        # necessary in this data and not sufficient -- Edge has produced a
        # visible round that stayed pending.
        first = observations[0] if observations else {}
        later_granted = [o["round"] for o in granted if o["round"] != 1]
        journal.step("every self-grant was the first launch of a series",
                     not later_granted,
                     first_round=first.get("promise"),
                     first_round_visibility=first.get("visibility"),
                     later_rounds_that_granted=later_granted or "none",
                     visibility_of_granted=[o.get("visibility")
                                            for o in granted],
                     visibility_of_pending=sorted(
                         {o.get("visibility") for o in pending}))
        journal.step("the finding stands and the safeguards stay", True,
                     note="these observations characterise F-BRW-018 -- the "
                          "grant is reproducible on a first launch and "
                          "correlates with the panel being the visible "
                          "document -- but they cannot distinguish it from "
                          "an automation-mode auto-accept, because every "
                          "round here runs under remote debugging. Whether a "
                          "normal, undebugged browser prompts is an "
                          "operator-witnessed observation.",
                     observations=len(observations))
    finally:
        server.shutdown()
        (evidence / "observations.json").write_text(
            json.dumps(observations, indent=2), encoding="utf-8")
        journal.write({"browser": binary, "rounds": rounds,
                       "wait_seconds": WAIT_SECONDS})
        print(f"\njournal {journal.path}")
        shutil.rmtree(scratch, ignore_errors=True)
    return journal


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", default="chrome")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--no-allowlist", action="store_true",
                        help="launch without --allowlisted-extension-id: the "
                             "experiment that tests whether the harness's own "
                             "flag is what skips the prompt")
    parser.add_argument("--force-visible", action="store_true",
                        help="bring the panel to the front before requesting: "
                             "the experiment that isolates what decides the "
                             "grant")
    args = parser.parse_args()
    binaries = {pathlib.Path(b).stem.lower(): b for b in cdp.available()}
    chosen = binaries.get(args.browser.lower())
    if not chosen:
        raise SystemExit(f"{args.browser} not found; have {list(binaries)}")
    run(chosen, args.rounds, force_visible=args.force_visible,
        allowlist=not args.no_allowlist)
