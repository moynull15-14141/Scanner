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
      sendResponse(snapshot());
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
