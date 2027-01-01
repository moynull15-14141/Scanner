/**
 * SCANER content script.
 *
 * Injected only when a person opens the extension on a tab (activeTab +
 * scripting), never declared for all URLs. It reads the form, reports what it
 * found, and writes values the backend released after an explicit
 * confirmation. It holds no credential and never contacts the network: every
 * request goes through the service worker and the native host.
 *
 * Defects this replaces (REC-04 register)
 * ---------------------------------------
 * **F-BRW-007 -- re-injected on every detect.** The popup called
 * `chrome.scripting.executeScript` each time Detect was pressed, so a second
 * press added a second copy of every listener and a third added a third. Each
 * copy answered the same message, so `sendMessage` resolved with whichever
 * replied first and the rest wrote to a page that already had another copy
 * observing it. The guard below makes injection idempotent: the script
 * installs once per frame and later injections return immediately.
 *
 * **F-BRW-006 -- a native-host process per DOM mutation.** The old observer
 * called `chrome.runtime.sendMessage({type: "form-changed"})` on every
 * mutation, and the worker answered each one by spawning
 * `chrome.runtime.connectNative`. A React page that re-renders on keystroke
 * produced hundreds of process launches a second. Worse, it did that while
 * carrying a live preview, so the thing most likely to be running during a
 * fill was a fork bomb. Mutations are now coalesced locally, compared against
 * the last fingerprint, and only a *material* change is reported -- once.
 */
(function () {
  "use strict";

  // --- F-BRW-007: install exactly once per frame ---------------------------
  if (window.__scanerContentInstalled) return;
  window.__scanerContentInstalled = true;

  const Fields = self.ScanerFields;
  let compiledPolicy = null;
  let lastFingerprint = null;
  let watching = false;
  let changeTimer = null;

  function snapshot() {
    return Fields.detect(document, window, compiledPolicy);
  }

  /**
   * Resolve a target back to its control.
   *
   * By the control key from detection, not by name: two controls can share a
   * name (radio groups, repeated sections), and `querySelector('[name=x]')`
   * returns the first, which is how a value approved for the second section
   * gets written into the first.
   */
  function controlFor(key) {
    const controls = Array.from(
      document.querySelectorAll("input, select, textarea"));
    for (let i = 0; i < controls.length; i += 1) {
      if (Fields.controlKey(controls[i], i) === key) return controls[i];
    }
    return null;
  }

  function setValue(el, value) {
    // React and Vue track the value through the prototype setter; assigning
    // el.value directly updates the DOM but leaves the framework's state
    // stale, so the page reverts the field on its next render.
    const prototype = el.tagName === "SELECT" ? HTMLSelectElement.prototype
      : el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype
        : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(prototype, "value")?.set;
    if (setter) setter.call(el, value); else el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function selectOption(el, value) {
    const wanted = Fields.normalise(value);
    for (const option of Array.from(el.options)) {
      if (option.value === value ||
        Fields.normalise(option.textContent) === wanted ||
        Fields.normalise(option.value) === wanted) {
        el.value = option.value;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
      }
    }
    return false;
  }

  /**
   * Write approved values.
   *
   * `approved` is {target: value} from the backend's confirm response.
   * `plan` carries the per-target decisions the person made in the popup,
   * including whether an existing value may be replaced.
   */
  function fill(approved, plan) {
    const report = { filled: [], skipped: [], blocked: [], failed: [] };
    const byTarget = new Map((plan || []).map((p) => [p.target, p]));

    for (const [target, value] of Object.entries(approved || {})) {
      const decision = byTarget.get(target);
      if (!decision) {
        // The backend released a target the person did not approve in this
        // round. Refuse it rather than write it.
        report.failed.push({ target, reason: "not_in_approved_plan" });
        continue;
      }
      const el = controlFor(decision.key);
      if (!el) {
        report.failed.push({ target, reason: "control_no_longer_present" });
        continue;
      }

      // Re-check policy against the live control immediately before writing.
      // Between preview and now the page may have relabelled the field.
      const label = Fields.signalsFor(el, document)
        .find((s) => s.kind === "label")?.text || "";
      const fieldType = el.tagName === "SELECT" ? "select"
        : el.tagName === "TEXTAREA" ? "textarea" : (el.type || "text");
      const verdict = Fields.policyVerdict(compiledPolicy,
        { target, label, fieldType });
      if (verdict) {
        report.blocked.push({ target, category: verdict.category });
        continue;
      }
      if (!Fields.isVisible(el, window)) {
        report.skipped.push({ target, reason: "not_fillable" });
        continue;
      }
      // Never overwrite what a person typed unless they said so for this
      // field, in this round.
      const occupied = Boolean(el.value) &&
        !(el.type === "checkbox" || el.type === "radio");
      if (occupied && !decision.overwrite) {
        report.skipped.push({ target, reason: "existing_value_kept" });
        continue;
      }

      try {
        if (el.tagName === "SELECT") {
          if (!selectOption(el, value)) {
            report.failed.push({ target, reason: "no_matching_option" });
            continue;
          }
        } else if (el.type === "checkbox" || el.type === "radio") {
          const truthy = ["yes", "true", "on", "1", "/yes"]
            .includes(String(value).toLowerCase());
          const matchesOwnValue = el.value &&
            Fields.normalise(el.value) === Fields.normalise(value);
          el.checked = matchesOwnValue || truthy;
          el.dispatchEvent(new Event("change", { bubbles: true }));
        } else {
          setValue(el, value);
        }
        report.filled.push({ target });
      } catch (err) {
        report.failed.push({ target, reason: "write_failed" });
      }
    }
    // Writing changes the DOM, so the fingerprint everyone holds is now
    // stale. Refresh it here rather than letting the observer report our own
    // fill as a suspicious change.
    lastFingerprint = snapshot().fingerprint;
    return report;
  }

  /* --------------------------------------------------- inline Smart Autofill
   *
   * A small affordance anchored to the control the operator is actually in,
   * offering the two workflows section 14 names: this field, or every matched
   * field. It is a *trigger*, not a panel:
   *
   * * **It holds no value.** It names the field and the actions. Putting a
   *   proposed passport number into the page's own DOM would hand identity
   *   data to the page before anybody approved anything, which is the one
   *   thing the preview-then-confirm design exists to prevent. The proposal,
   *   the provenance and the confirmation stay in the privileged panel.
   * * **There is exactly one of it, ever** (F-BRW-008). The node is created
   *   once per frame and moved; it is never appended a second time, and it
   *   has no confirm button to accumulate. The defect the finding describes
   *   -- a confirm button added on each render -- cannot occur in a surface
   *   that renders once and confirms nothing.
   * * **It goes stale loudly.** It is removed when the control loses focus,
   *   when the form changes materially, and on navigation, so a suggestion
   *   never outlives the field it was anchored to.
   * * **It offers nothing the policy refuses.** Eligibility is read from the
   *   same detection and the same compiled policy the panel uses; there is no
   *   second matcher and no second policy here.
   */
  let inlineWired = false;    // listeners installed once per frame
  let inline = null;          // the single host node, or null
  let inlineParts = null;     // its shadow-root children, kept by reference
  let inlineFor = null;       // the control it is anchored to

  function inlineBuild() {
    const host = document.createElement("div");
    // An attribute a page author can see, so a site that genuinely does not
    // want an overlay can style it away -- but nothing a page can read a
    // value out of, because there is no value in it.
    host.setAttribute("data-scaner-inline", "");
    // `all:initial` first, then the positioning. The other way round it
    // resets what precedes it: the first runtime journey found the host laid
    // out in normal flow at the foot of the document, visible, clickable in
    // principle and nowhere near the field it claimed to belong to.
    host.style.cssText = "all:initial;position:absolute;display:block;" +
      "z-index:2147483647;pointer-events:auto";
    // Open, not closed. The affordance carries no value and no authority --
    // its buttons only ask SCANER's own panel to open -- so hiding it from
    // the page buys little, while an open root lets accessibility tooling and
    // the runtime journey see the actual controls rather than guess at their
    // coordinates. A page that reaches in and clicks one gets nothing: the
    // handler below ignores untrusted events, and the browser will not open a
    // side panel without a gesture it recognises.
    const root = host.attachShadow({ mode: "open" });
    const box = document.createElement("div");
    box.style.cssText = "font:12px/1.4 'Segoe UI',system-ui,sans-serif;" +
      "background:#10223a;color:#fff;border-radius:6px;padding:6px 8px;" +
      "box-shadow:0 4px 14px rgba(0,0,0,.3);display:flex;gap:6px;" +
      "align-items:center;white-space:nowrap";
    const label = document.createElement("span");
    const one = document.createElement("button");
    const all = document.createElement("button");
    for (const [button, text] of [[one, "Fill this field"],
                                  [all, "Fill all matched"]]) {
      button.textContent = text;
      button.type = "button";
      button.style.cssText = "font:inherit;cursor:pointer;border:none;" +
        "border-radius:4px;padding:3px 8px;background:#2b5f9e;color:#fff";
    }
    box.append(label, one, all);
    root.append(box);
    document.documentElement.appendChild(host);
    return { host, parts: { label, one, all } };
  }

  /* The detection record for a control, or null. The inline surface must not
     decide for itself what is fillable. */
  function inlineCandidate(el, state) {
    if (!compiledPolicy) return null;            // panel has not detected yet
    const key = controlKeyOf(el);
    if (!key) return null;
    const found = state.fields.find((f) => f.key === key);
    if (!found || found.blocked || !found.supported) return null;
    return found;
  }

  function controlKeyOf(el) {
    const controls = Array.from(
      document.querySelectorAll("input, select, textarea"));
    const index = controls.indexOf(el);
    return index === -1 ? null : Fields.controlKey(el, index);
  }

  function inlineHide() {
    if (inline) inline.style.display = "none";
    inlineFor = null;
  }

  function inlineShow(el) {
    // One detection read per appearance, reused for both the candidate and
    // the matched count.
    const state = snapshot();
    const found = inlineCandidate(el, state);
    if (!found) return inlineHide();

    if (!inline) {
      const built = inlineBuild();
      inline = built.host;
      inlineParts = built.parts;
    }
    inlineFor = el;

    const matched = state.fields.filter(
      (f) => f.sourceKey && !f.blocked && f.supported).length;
    inlineParts.label.textContent = "SCANER";
    inlineParts.one.disabled = !found.sourceKey;
    inlineParts.one.title = found.sourceKey
      ? "Open SCANER's panel with this field selected"
      : "SCANER holds no matched field for this control";
    inlineParts.all.disabled = matched === 0;
    inlineParts.all.textContent = `Fill all matched (${matched})`;

    // Only a real click. A synthetic one dispatched by page script is not the
    // operator asking for anything.
    inlineParts.one.onclick = (e) => {
      if (e.isTrusted) inlineAsk("one", found.key);
    };
    inlineParts.all.onclick = (e) => {
      if (e.isTrusted) inlineAsk("all", found.key);
    };

    inlinePosition();
    inline.style.display = "block";
  }

  function inlinePosition() {
    if (!inline || !inlineFor) return;
    const rect = inlineFor.getBoundingClientRect();
    inline.style.left = `${Math.round(rect.left + window.scrollX)}px`;
    inline.style.top = `${Math.round(rect.bottom + window.scrollY + 4)}px`;
  }

  /* Ask the privileged panel to take it from here.
   *
   * Nothing is filled by this click. It carries which control was in focus
   * and which workflow the operator chose; the panel does the proposal, shows
   * the provenance and takes the confirmation. If the panel cannot be opened
   * -- the browser refuses a programmatic open outside a gesture it
   * recognises -- the operator is told to open it from the toolbar rather
   * than left with a button that silently does nothing. */
  function inlineAsk(mode, key) {
    const now = snapshot();
    chrome.runtime.sendMessage({
      type: "inline-autofill", mode, key,
      origin: now.origin, fingerprint: now.fingerprint,
    }).then((reply) => {
      if (reply && reply.opened) return inlineHide();
      if (inlineParts) {
        inlineParts.label.textContent =
          "Open SCANER from the toolbar to continue";
      }
    }).catch(() => {
      if (inlineParts) inlineParts.label.textContent = "SCANER is not running";
    });
  }

  function startInline() {
    // Detect is pressed more than once in a session. Installing these
    // listeners on each press is the F-BRW-007 defect with a different name.
    if (inlineWired) return;
    inlineWired = true;
    document.addEventListener("focusin", (event) => {
      const el = event.target;
      if (el && el.matches && el.matches("input, select, textarea")) {
        inlineShow(el);
      }
    }, true);
    // A blur that moves into the affordance itself must not dismiss it; a
    // blur that leaves the field entirely must.
    document.addEventListener("focusout", (event) => {
      setTimeout(() => {
        if (inlineFor && document.activeElement !== inlineFor) inlineHide();
      }, 150);
    }, true);
    // Scrolling moves the control, so the affordance follows it. It must not
    // re-run detection to do that: a full document scan on every scroll event
    // is how a helpful overlay becomes a janky page.
    window.addEventListener("scroll", inlinePosition, true);
    window.addEventListener("resize", inlinePosition);
  }

  // --- F-BRW-006: coalesce mutations, report material change once ----------
  function startWatching() {
    if (watching) return;
    watching = true;
    lastFingerprint = snapshot().fingerprint;

    const observer = new MutationObserver(() => {
      if (changeTimer) clearTimeout(changeTimer);
      // One check after the page settles, not one per mutation.
      changeTimer = setTimeout(() => {
        changeTimer = null;
        const now = snapshot();
        if (now.fingerprint === lastFingerprint) return;   // nothing material
        lastFingerprint = now.fingerprint;
        // A suggestion anchored to a control that may no longer be the same
        // control is a stale suggestion.
        inlineHide();
        chrome.runtime.sendMessage({
          type: "form-changed",
          fingerprint: now.fingerprint,
          origin: now.origin,
          href: now.href,
        }).catch(() => { /* worker asleep; the next detect resyncs */ });
      }, 400);
    });
    observer.observe(document.documentElement,
      { childList: true, subtree: true, attributes: true,
        attributeFilter: ["name", "id", "type", "disabled", "aria-label"] });

    // Single-page navigation changes the document without a page load. The
    // origin may stay the same while the form becomes a different form, so a
    // preview taken before the route change must not survive it.
    const announce = () => {
      inlineHide();
      const now = snapshot();
      lastFingerprint = now.fingerprint;
      chrome.runtime.sendMessage({
        type: "navigated", fingerprint: now.fingerprint,
        origin: now.origin, href: now.href,
      }).catch(() => {});
    };
    window.addEventListener("popstate", announce);
    window.addEventListener("hashchange", announce);
    for (const method of ["pushState", "replaceState"]) {
      const original = history[method];
      history[method] = function patched() {
        const result = original.apply(this, arguments);
        setTimeout(announce, 0);
        return result;
      };
    }
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === "ping") { sendResponse({ ok: true }); return; }
    if (msg.type === "detect") {
      compiledPolicy = Fields.compilePolicy(msg.policy);
      startWatching();
      startInline();
      sendResponse(snapshot());
      return;
    }
    if (msg.type === "dismiss-inline") {
      // The panel lost its connection, or the operator closed it. An
      // affordance that offers to fill from a service that is not there is a
      // lie the page is telling on SCANER's behalf.
      inlineHide();
      sendResponse({ dismissed: true });
      return;
    }
    if (msg.type === "verify-fingerprint") {
      sendResponse({ fingerprint: snapshot().fingerprint });
      return;
    }
    if (msg.type === "fill") {
      // Last gate before writing: the form must still be the one that was
      // previewed. The server cannot check this -- it cannot see the DOM --
      // so it is checked here, and the server separately refuses a stale or
      // replayed nonce and re-validates eligibility.
      const now = snapshot();
      if (now.fingerprint !== msg.fingerprint) {
        sendResponse({ refused: "form_changed_since_preview" });
        return;
      }
      if (now.origin !== msg.origin) {
        sendResponse({ refused: "origin_changed_since_preview" });
        return;
      }
      sendResponse(fill(msg.approved, msg.plan));
      return;
    }
    return undefined;
  });
})();
