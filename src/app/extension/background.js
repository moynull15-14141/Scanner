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


/* ---------------------------------------------------------- site mappings
 *
 * When somebody resolves an ambiguous field by hand, that decision is worth
 * keeping: the same visa form will be filled again next week, and making a
 * person re-answer the same question is how a tool trains them to click
 * through without reading.
 *
 * What is stored is a mapping only -- which control on which origin the
 * operator said corresponds to which SCANER field. No value, no person, no
 * document, no token. Nothing here identifies whose data was filled, or what
 * was filled with it; it is a statement about the shape of a website.
 *
 * Each site's record carries a version, bumped on every correction, and the
 * policy version in force when it was saved. A remembered mapping is a
 * matching hint and never a permission: every field still goes through the
 * field policy and the server still re-decides at preview and again at
 * confirm. A stored mapping cannot make a blocked field fillable.
 */
const MAP_PREFIX = "sitemap:";
const MAP_LIMIT = 200;          // per origin; a form that large is not a form

function mapKey(origin) { return MAP_PREFIX + origin; }

async function loadMappings(origin) {
  try {
    const store = await chrome.storage.local.get(mapKey(origin));
    const record = store[mapKey(origin)];
    if (!record || typeof record !== "object") return null;
    return record;
  } catch (err) { return null; }
}

async function saveMapping(origin, controlKey, sourceKey, policyVersion) {
  if (!origin || !controlKey || !sourceKey) return { saved: false };
  const existing = (await loadMappings(origin))
    || { version: 0, entries: {}, policyVersion: "" };
  const entries = existing.entries || {};
  if (!(controlKey in entries) && Object.keys(entries).length >= MAP_LIMIT) {
    return { saved: false, reason: "too_many_fields_for_one_site" };
  }
  entries[controlKey] = { sourceKey, savedAt: Date.now() };
  const record = {
    version: (existing.version || 0) + 1,
    policyVersion: policyVersion || existing.policyVersion || "",
    updatedAt: Date.now(),
    entries,
  };
  try {
    await chrome.storage.local.set({ [mapKey(origin)]: record });
    return { saved: true, version: record.version,
             fields: Object.keys(entries).length };
  } catch (err) {
    return { saved: false, reason: "storage_unavailable" };
  }
}

async function forgetMappings(origin) {
  try {
    const had = await loadMappings(origin);
    await chrome.storage.local.remove(mapKey(origin));
    return { forgotten: Boolean(had),
             fields: had ? Object.keys(had.entries || {}).length : 0 };
  } catch (err) { return { forgotten: false }; }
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
          // Where each proposed value came from. Labels and instance state
          // only -- no value, no single-use token, no identifier of a
          // person. (Not even the word, in a comment: the projection is
          // checked by a test that reads this block as text.) The first
          // runtime journey through this path found the panel's new "From"
          // column reading "source not reported" on every row, because this
          // projection did not forward it: the server described the source
          // and the worker dropped the description on the floor.
          provenance_detail: result.provenance_detail,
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
          // Where each released value came from, so the result summary can
          // say what was filled and from which document (F-BRW-019). Labels
          // only; no value and no identifier of a person.
          provenance: released.provenance_detail || {},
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

      /* The inline affordance asking the privileged panel to take over.
       *
       * Nothing is proposed or filled here. The intent -- which control, and
       * which of the two workflows -- is recorded in session storage, which
       * does not survive a browser restart and holds no value, and the side
       * panel is opened so the operator can see the proposal, its provenance,
       * and confirm it. If the browser refuses to open the panel (it requires
       * a user gesture it recognises, and a message relayed from a content
       * script is not always one), the refusal is reported back so the page
       * can say "open SCANER from the toolbar" instead of appearing broken. */
      case "inline-autofill": {
        const tabId = sender.tab && sender.tab.id;
        if (!tabId) { sendResponse({ opened: false, reason: "no_tab" }); return; }
        await setSession({
          panelIntent: {
            mode: msg.mode === "all" ? "all" : "one",
            key: msg.key,
            origin: msg.origin,
            fingerprint: msg.fingerprint,
            tabId,
            at: Date.now(),
          },
        });
        let opened = false;
        let reason = "";
        try {
          if (chrome.sidePanel && chrome.sidePanel.open) {
            await chrome.sidePanel.setOptions(
              { tabId, path: "popup.html", enabled: true });
            await chrome.sidePanel.open({ tabId });
            opened = true;
          } else {
            reason = "side_panel_unavailable";
          }
        } catch (err) {
          reason = String(err && err.message ? err.message : err).slice(0, 160);
        }
        sendResponse({ opened, reason });
        return;
      }

      case "panel-intent": {
        // Read once. An intent that has been acted on must not be replayed
        // into the next panel the operator opens by hand.
        const held = (await getSession("panelIntent")).panelIntent || null;
        await chrome.storage.session.remove("panelIntent").catch(() => {});
        sendResponse({ intent: held });
        return;
      }

      case "site-mappings": {
        sendResponse({ record: await loadMappings(msg.origin) });
        return;
      }
      case "remember-mapping": {
        sendResponse(await saveMapping(msg.origin, msg.controlKey,
                                       msg.sourceKey, msg.policyVersion));
        return;
      }
      case "forget-mappings": {
        // A correction the operator no longer wants must be removable without
        // uninstalling anything, and removing it must also retire any preview
        // that was built on it.
        const result = await forgetMappings(msg.origin);
        if (preview && preview.origin === msg.origin) {
          await invalidatePreview("site_mappings_forgotten");
        }
        sendResponse(result);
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
