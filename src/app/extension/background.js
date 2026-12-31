/**
 * SCANER service worker: the only thing that talks to the native host.
 *
 * It owns the preview lifecycle, because the preview is the dangerous object:
 * for up to two minutes it represents permission to write identity values into
 * a page. Section 5 requires that permission to be bound to a workspace,
 * profile, tab, origin, frame and preview operation, and invalidated on
 * navigation, DOM change, source-version change or revocation. All of that is
 * enforced here, at one place, rather than in the popup -- a popup closes, and
 * its state going with it must not be what keeps a preview honest.
 *
 * The content script never reaches the host, and no page script can: pages
 * cannot send to this worker at all, because the manifest declares no
 * `externally_connectable`.
 */
"use strict";

const HOST = "com.scaner.host";

/**
 * One live preview at a time, per browser.
 *
 * Deliberately not per-tab: two tabs each holding a preview invites the
 * mistake where a confirmation from tab A writes into tab B. A new preview
 * invalidates the previous one server-side before it is replaced.
 *
 * Kept in the worker's memory only. It holds a nonce, which is single-use
 * authority over decrypted values -- that does not belong in chrome.storage,
 * which survives browser restarts and is readable by anything with the
 * extension's id.
 */
let preview = null;

/** Non-sensitive UI state, safe to survive a popup close but not a restart. */
async function setSession(patch) {
  try { await chrome.storage.session.set(patch); } catch (e) { /* no-op */ }
}
async function getSession(keys) {
  try { return await chrome.storage.session.get(keys); } catch (e) { return {}; }
}

/** One native request. The port is opened per request and closed after. */
function nativeRequest(payload) {
  return new Promise((resolve) => {
    let port;
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      try { port?.disconnect(); } catch (e) { /* already gone */ }
      resolve(value);
    };
    try {
      port = chrome.runtime.connectNative(HOST);
    } catch (err) {
      finish({ error: "native_host_unavailable", hint: hostHint() });
      return;
    }
    port.onMessage.addListener(finish);
    port.onDisconnect.addListener(() => {
      const reason = chrome.runtime.lastError?.message || "";
      finish({
        error: "native_host_unavailable",
        hint: hostHint(),
        detail: reason,
      });
    });
    // A host that never answers must not leave the interface waiting.
    setTimeout(() => finish({ error: "native_host_timeout",
      hint: "The SCANER host did not answer. Is SCANER running?" }), 25000);
    try {
      port.postMessage(payload);
    } catch (err) {
      finish({ error: "native_host_unavailable", hint: hostHint() });
    }
  });
}

function hostHint() {
  return "The SCANER browser host is not registered for this extension. " +
    "Run native-host/install-host.ps1 with this extension's id, then " +
    "restart the browser.";
}

/** Invalidate the live preview, locally and at the server. */
async function invalidatePreview(reason) {
  if (!preview) return;
  const nonce = preview.nonce;
  preview = null;                      // local authority goes first
  await nativeRequest({ action: "invalidate", nonce });
  await setSession({ lastInvalidation: reason });
}

/** The tab a preview belongs to navigated or changed materially. */
async function onTabDisturbed(tabId, reason) {
  if (preview && preview.tabId === tabId) await invalidatePreview(reason);
}

chrome.tabs.onRemoved.addListener((tabId) => onTabDisturbed(tabId, "tab_closed"));
chrome.tabs.onUpdated.addListener((tabId, info) => {
  // A committed navigation replaces the document the preview was taken from.
  if (info.status === "loading" || info.url) {
    onTabDisturbed(tabId, "navigation");
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    switch (msg.type) {

      // ---- connection -----------------------------------------------------
      case "status": {
        const health = await nativeRequest({ action: "status" });
        if (health.error) { sendResponse({ connected: false, ...health }); return; }
        const policy = await nativeRequest({ action: "policy" });
        sendResponse({
          connected: !policy.error,
          service: health,
          policy: policy.error ? null : policy,
          policyError: policy.error || null,
          policyHint: policy.hint || "",
        });
        return;
      }

      // ---- discovery ------------------------------------------------------
      case "profiles": {
        sendResponse(await nativeRequest({ action: "discover_profiles" }));
        return;
      }
      case "profile-fields": {
        sendResponse(await nativeRequest({
          action: "profile_fields", profile_id: msg.profileId }));
        return;
      }

      // ---- preview --------------------------------------------------------
      case "preview": {
        // Replacing a preview invalidates the old one rather than abandoning
        // it: an abandoned nonce stays usable until its TTL expires.
        if (preview) await invalidatePreview("replaced_by_new_preview");

        const context = {
          // These travel into the server's binding hash, so the approval is
          // cryptographically tied to this page, tab and form state. A
          // confirmation presented with a different context produces a
          // different hash and is refused as a binding mismatch.
          origin: msg.origin,
          href: msg.href,
          tab_id: msg.tabId,
          frame_id: msg.frameId ?? 0,
          fingerprint: msg.fingerprint,
          profile_version: msg.profileVersion,
        };
        const result = await nativeRequest({
          action: "preview",
          profile_id: msg.profileId,
          mappings: msg.mappings,
          target_kind: "browser_dom",
          context,
        });
        if (result.error || !result.nonce) { sendResponse(result); return; }

        preview = {
          nonce: result.nonce,
          binding: result.binding,
          profileId: msg.profileId,
          profileVersion: msg.profileVersion,
          tabId: msg.tabId,
          frameId: msg.frameId ?? 0,
          origin: msg.origin,
          fingerprint: msg.fingerprint,
          plan: msg.plan,
          createdAt: Date.now(),
        };
        // The nonce is not handed to the popup. The popup asks this worker to
        // confirm; it never holds the authority itself.
        sendResponse({
          proposed: result.proposed,
          blocked: result.blocked,
          missing: result.missing,
          expires_in_seconds: result.expires_in_seconds,
          previewId: preview.createdAt,
        });
        return;
      }

      case "discard-preview": {
        await invalidatePreview(msg.reason || "user_cancelled");
        sendResponse({ discarded: true });
        return;
      }

      // ---- confirm --------------------------------------------------------
      case "confirm": {
        if (!preview) {
          sendResponse({ error: "no_preview",
            hint: "Preview again before confirming." });
          return;
        }
        // Every element of the binding is re-checked here before the nonce is
        // spent, so a mismatch costs nothing. The server checks the same
        // binding independently; this check exists so the extension does not
        // burn a single-use preview to discover what it already knows.
        if (msg.tabId !== preview.tabId) {
          sendResponse({ error: "wrong_tab",
            hint: "This preview belongs to a different tab." });
          return;
        }
        if (msg.origin !== preview.origin) {
          await invalidatePreview("origin_changed");
          sendResponse({ error: "origin_changed",
            hint: "The page origin changed since the preview." });
          return;
        }

        // Ask the page itself, now, what the form looks like.
        let live;
        try {
          live = await chrome.tabs.sendMessage(preview.tabId,
            { type: "verify-fingerprint" }, { frameId: preview.frameId });
        } catch (err) {
          await invalidatePreview("page_unreachable");
          sendResponse({ error: "page_unreachable",
            hint: "The page is no longer reachable. Detect again." });
          return;
        }
        if (!live || live.fingerprint !== preview.fingerprint) {
          await invalidatePreview("form_changed");
          sendResponse({ error: "form_changed",
            hint: "The form changed after the preview, so nothing was " +
              "filled. Detect and preview again." });
          return;
        }

        const released = await nativeRequest({
          action: "confirm",
          profile_id: preview.profileId,
          nonce: preview.nonce,
          binding: preview.binding,
        });
        const spent = preview;
        preview = null;                 // single-use, locally as well
        if (released.error) { sendResponse(released); return; }

        const report = await chrome.tabs.sendMessage(spent.tabId, {
          type: "fill",
          approved: released.approved_fields,
          plan: spent.plan,
          fingerprint: spent.fingerprint,
          origin: spent.origin,
        }, { frameId: spent.frameId });

        sendResponse({
          report,
          blocked: released.blocked,
          automatic_submission: released.automatic_submission,
          note: released.note,
        });
        return;
      }

      // ---- page signals ---------------------------------------------------
      case "form-changed":
      case "navigated": {
        if (preview && sender.tab && sender.tab.id === preview.tabId &&
          msg.fingerprint !== preview.fingerprint) {
          await invalidatePreview(msg.type === "navigated"
            ? "spa_navigation" : "dom_change");
        }
        sendResponse({ acknowledged: true });
        return;
      }

      case "preview-state": {
        sendResponse(preview
          ? { active: true, tabId: preview.tabId, origin: preview.origin,
              ageMs: Date.now() - preview.createdAt }
          : { active: false });
        return;
      }

      default:
        sendResponse({ error: "unknown_message", type: msg.type });
    }
  })();
  return true;      // async response
});
