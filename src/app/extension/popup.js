/**
 * SCANER Autofill popup.
 *
 * The operator journey, in the order section 6 asks for it to be demonstrated:
 * connect, choose a person, choose a document instance, detect fields, inspect
 * matches, preview, confirm, see what actually happened.
 *
 * Two rules shape this file.
 *
 * It never holds authority. The nonce stays in the service worker; the popup
 * asks the worker to confirm. A popup is closed by clicking outside it, and a
 * preview whose validity depended on a window staying open would be a preview
 * nobody could account for.
 *
 * It never builds DOM from strings. Field labels and option text come from a
 * webpage, and a page that puts markup in a label would otherwise have its
 * markup rendered inside the extension's own privileged page. Everything goes
 * in through textContent. The CSP forbids inline script regardless, but a page
 * should not get to decide what the extension's interface contains.
 */
"use strict";

const ui = (id) => document.getElementById(id);

const state = {
  connected: false,
  policy: null,
  siteMappings: null,
  detailReady: null,
  profiles: [],
  profile: null,
  profileDetail: null,
  detection: null,
  tabId: null,
  frameId: 0,
  selected: new Set(),
  previewed: null,
  /* An intent handed over by the inline affordance, applied once the fields
     are detected. */
  intent: null,
  /* Which document instance the operator picked, "" meaning they have not
     picked one. A person can hold two passports; SCANER refuses to choose
     between them, so this is how the operator does it. */
  instanceChoice: "",
};

/* ------------------------------------------------------------------ utils */

function send(message) {
  return chrome.runtime.sendMessage(message);
}

function show(id, visible = true) { ui(id).hidden = !visible; }

function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}

function confidenceBadge(field) {
  if (field.blocked) {
    return el("span", field.blockedCategory || "blocked", "badge badge-blocked");
  }
  if (field.ambiguous) return el("span", "ambiguous", "badge badge-ambig");
  if (!field.sourceKey) return el("span", "no match", "badge badge-low");
  const c = field.confidence;
  const kind = c >= 0.9 ? "high" : c >= 0.8 ? "medium" : "low";
  return el("span", `${kind} ${c.toFixed(2)}`, `badge badge-${kind}`);
}

/* Which page is the operator actually looking at?
 *
 * An action popup has no tab of its own, so { currentWindow: true } resolves
 * to the page behind it. But the same panel is reachable as an ordinary tab --
 * that is how it is opened from the extensions page, and how the REC-05
 * verification harness drives it -- and there the identical query returns the
 * panel itself. SCANER would then detect fields in its own interface and offer
 * to fill them, which is both useless and a way to get the panel to describe
 * its own DOM back to itself.
 *
 * So resolve the target explicitly rather than by proximity: the active tab of
 * an ordinary browser window that is not an extension page. */
async function activeTab() {
  const isPage = (tab) => tab && typeof tab.url === "string"
    && !tab.url.startsWith("chrome-extension://")
    && !tab.url.startsWith("chrome://")
    && !tab.url.startsWith("edge://");

  const [here] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (isPage(here)) return here;

  // The panel is in a window of its own. Prefer the window the operator last
  // had in front, then any other ordinary window, so a second monitor or a
  // detached panel still targets something predictable.
  const ordered = [];
  try {
    const focused = await chrome.windows.getLastFocused({ populate: true });
    if (focused && focused.type === "normal") ordered.push(focused);
  } catch (ignored) { /* no focused window; fall through to the full list */ }
  const all = await chrome.windows.getAll({ populate: true });
  for (const win of all) {
    if (win.type !== "normal") continue;
    if (!ordered.some((seen) => seen.id === win.id)) ordered.push(win);
  }
  for (const win of ordered) {
    const active = (win.tabs || []).find((tab) => tab.active && isPage(tab));
    if (active) return active;
  }
  return null;
}

/* ------------------------------------------------------------- connection */

async function refreshConnection() {
  const result = await send({ type: "status" });
  const node = ui("connection");
  const hint = ui("connection-hint");
  state.connected = Boolean(result.connected);
  state.policy = result.policy || null;

  if (!state.connected) {
    node.textContent = result.error === "native_host_unavailable"
      ? "Not connected: the SCANER browser host is not reachable."
      : `Not connected: ${result.error || result.policyError || "unknown"}`;
    node.className = "status status-bad";
    const text = result.hint || result.policyHint || "";
    hint.textContent = text;
    hint.hidden = !text;
    return;
  }

  node.textContent = "Connected to SCANER on this machine.";
  node.className = "status status-ok";
  hint.hidden = true;
  show("person-section", true);
  show("detect-section", true);
  await loadProfiles();
}

/* ---------------------------------------------------------------- people */

async function loadProfiles() {
  const result = await send({ type: "profiles" });
  if (result.error) {
    ui("profile-list").replaceChildren(
      el("li", `Could not list people: ${result.hint || result.error}`, "empty"));
    return;
  }
  state.profiles = result.profiles || [];
  renderProfiles();
}

function renderProfiles() {
  const query = ui("profile-search").value.trim().toLowerCase();
  const list = ui("profile-list");
  clear(list);

  const matches = state.profiles.filter((p) =>
    !query || p.display_name.toLowerCase().includes(query));

  if (matches.length === 0) {
    list.appendChild(el("li", state.profiles.length
      ? "No person matches that search."
      : "This workspace has no active people yet.", "empty"));
    return;
  }

  for (const profile of matches) {
    const item = document.createElement("li");
    const button = el("button", profile.display_name);
    button.type = "button";
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected",
      String(state.profile?.id === profile.id));
    button.appendChild(el("span", `version ${profile.version}`, "meta"));
    button.onclick = () => chooseProfile(profile);
    item.appendChild(button);
    list.appendChild(item);
  }
}

async function chooseProfile(profile) {
  state.profile = profile;
  state.profileDetail = null;
  state.selected.clear();
  await discardPreview("person_changed");
  renderProfiles();

  const chosen = ui("profile-chosen");
  chosen.textContent = `Filling from: ${profile.display_name}`;
  chosen.hidden = false;

  // Detect may be pressed while this is still in flight. Hold the promise so
  // detect can wait for it: without the person's field list the table cannot
  // say where a value would come from, and every row reads "not held for this
  // person" -- which is not a slower answer, it is a wrong one.
  state.detailReady = send({ type: "profile-fields", profileId: profile.id });
  const detail = await state.detailReady;
  if (detail.error) {
    ui("document-list").replaceChildren(
      el("li", `Could not read this person's fields: ` +
        `${detail.hint || detail.error}`, "empty"));
    show("document-section", true);
    return;
  }
  state.profileDetail = detail;
  // A choice belongs to the person it was made for.
  if (!(detail.document_instances || []).some(
        (i) => i.link_id === state.instanceChoice)) {
    state.instanceChoice = "";
  }
  renderDocuments();
  if (state.detection) renderFields();
  // Opened from the page: the operator has already said which field and which
  // workflow, so the one remaining step before they see a proposal is reading
  // the form. Detecting is read-only and changes nothing on the page.
  if (state.intent && !state.detection) await detect();
}

/* ----------------------------------------------------- document instances */

function renderDocuments() {
  const list = ui("document-list");
  clear(list);
  const instances = state.profileDetail?.document_instances || [];
  show("document-section", true);

  if (instances.length === 0) {
    list.appendChild(el("li",
      "No documents are linked to this person. Person-scoped fields can " +
      "still be filled.", "empty"));
    return;
  }

  // The list used to be a read-out: it named the instances and gave the
  // operator no way to say which one to fill from, so a person holding two
  // eligible passports could not be filled for at all -- the server refuses
  // to choose, and nothing in the panel could choose either (F-BRW-019).
  list.appendChild(instanceButton({
    link_id: "",
    document_title: "Decide automatically",
    state: "auto",
  }, "SCANER fills from the one eligible instance. If a person holds more "
   + "than one, it refuses rather than guessing, and asks you here."));

  for (const instance of instances) {
    list.appendChild(instanceButton(instance, instanceMeta(instance)));
  }
}

/* What an instance's state means for filling, in the operator's terms. */
function instanceMeta(instance) {
  const expiry = instance.expires_at
    ? ` · expires ${String(instance.expires_at).slice(0, 10)}` : "";
  switch (instance.state) {
    case "current":
      return `current · ${instance.status}${expiry}`;
    case "superseded":
      return "superseded by a newer document of the same type · fields from "
        + "this instance are not eligible";
    case "expired":
      return `expired${expiry} · fields from this instance are not eligible`;
    default:
      return `not current · ${instance.status} · fields from this document `
        + "are not eligible until it is made current in SCANER";
  }
}

function instanceButton(instance, meta) {
  const item = document.createElement("li");
  const button = document.createElement("button");
  const chooseable = instance.state === "auto" || instance.state === "current";

  const label = instance.state === "auto"
    ? instance.document_title
    : [instance.document_title || "Untitled document",
       instance.document_type, instance.role].filter(Boolean).join(" · ");
  button.appendChild(el("span", label));
  button.appendChild(el("span", meta, "meta"));
  button.setAttribute("aria-selected",
    state.instanceChoice === instance.link_id ? "true" : "false");

  // An instance that cannot lawfully be filled from is shown with its reason
  // and is not selectable: "do not permit ambiguous or incompatible document
  // selection".
  button.disabled = !chooseable;
  if (chooseable) {
    button.onclick = () => {
      state.instanceChoice = instance.link_id;
      // A choice changes what would be proposed, so anything previewed under
      // the old choice is no longer what the operator approved.
      discardPreview("document-instance-changed");
      renderDocuments();
      if (state.detection) renderFields();
    };
  }
  item.appendChild(button);
  return item;
}

/* Permission for one site, asked for at the moment it is needed.
 *
 * Returns { granted, message }. A refusal is a normal outcome, not an error:
 * the operator is entitled to decide that SCANER should not read this page,
 * and the panel has to say what happened rather than appear broken. */
async function ensureSiteAccess(tab) {
  let origin;
  try {
    const url = new URL(tab.url);
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      return { granted: false, message:
        `SCANER can only fill ordinary web pages. This tab is ${url.protocol}` };
    }
    origin = `${url.protocol}//${url.host}/*`;
  } catch (err) {
    return { granted: false, message:
      "This tab has no address SCANER can ask permission for. Open the form "
      + "in a normal browser tab." };
  }

  if (await chrome.permissions.contains({ origins: [origin] })) {
    return { granted: true, message: "" };
  }
  let granted = false;
  try {
    granted = await chrome.permissions.request({ origins: [origin] });
  } catch (err) {
    // Chrome requires a user gesture for this. Reaching here means detect was
    // triggered some other way, which is worth saying plainly.
    return { granted: false, message:
      `SCANER needs your permission to read ${origin}. Click "Detect fields `
      + `on this page" to be asked.` };
  }
  return granted
    ? { granted: true, message: "" }
    : { granted: false, message:
        `Permission to read ${origin} was declined, so SCANER cannot see this `
        + `page's fields. Nothing was read. Click detect again to be asked `
        + `once more.` };
}

/* ---------------------------------------------------------------- fields */

async function detect() {
  const tab = await activeTab();
  if (!tab) {
    const note = ui("policy-warning");
    note.textContent = "No ordinary web page is open to fill. Open the form in "
      + "a browser tab, then detect fields again.";
    show("policy-warning", true);
    return;
  }
  state.tabId = tab.id;
  await discardPreview("re_detected");

  // SCANER holds no access to any website until a person grants it, one site
  // at a time. `activeTab` covers the case where the panel was opened from the
  // toolbar button, but it lasts only for that invocation and does not exist
  // at all when the panel is opened as a tab. Asking explicitly is both more
  // honest and more durable: the grant is per origin, visible on the browser's
  // own extension page, and revocable there without uninstalling anything.
  const access = await ensureSiteAccess(tab);
  if (!access.granted) {
    const note = ui("policy-warning");
    note.textContent = access.message;
    show("policy-warning", true);
    return;
  }
  show("policy-warning", false);

  // F-BRW-007: the content script guards against double installation, so
  // injecting again is harmless -- but it is still only done when the
  // existing copy does not answer, so the usual path injects nothing.
  let alive = false;
  try {
    const pong = await chrome.tabs.sendMessage(tab.id, { type: "ping" });
    alive = Boolean(pong?.ok);
  } catch (err) { alive = false; }

  if (!alive) {
    try {
      await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        // The generated field registry must be in the page before the
        // matcher, which refuses to match without it.
        files: ["field-registry.generated.js", "fields.js",
                "content.js"],
      });
    } catch (err) {
      ui("field-table").replaceChildren(el("p",
        "This page does not allow extensions to read it. Browser settings " +
        "pages and the Chrome Web Store are protected by the browser.",
        "empty"));
      return;
    }
  }

  // The person's field list is what the Source column and the correction
  // chooser are built from.
  if (state.detailReady) {
    try { await state.detailReady; } catch (err) { /* reported by chooseProfile */ }
  }

  let detection;
  try {
    detection = await chrome.tabs.sendMessage(tab.id,
      { type: "detect", policy: state.policy });
  } catch (err) {
    ui("field-table").replaceChildren(
      el("p", "The page did not respond. Reload it and try again.", "empty"));
    return;
  }

  state.detection = detection;
  state.selected.clear();
  await applyRememberedMappings(detection);
  ui("page-origin").textContent = `${detection.origin} · ` +
    `${detection.controlCount} control(s) on the page`;

  const warning = ui("policy-warning");
  if (!detection.policyLoaded) {
    warning.textContent =
      "The field-safety policy could not be loaded from SCANER, so blocked " +
      "fields cannot be marked here. Bulk actions are disabled; the server " +
      "still refuses every blocked field.";
    warning.hidden = false;
  } else {
    warning.hidden = true;
  }

  renderFields();
  applyPanelIntent();
  show("preview-section", true);
}

/* The panel opened from the page rather than the toolbar.
 *
 * The inline affordance records which control the operator was in and which
 * workflow they chose. That is a *selection*, not an approval: the panel
 * still proposes, still shows where each value came from and still waits for
 * the confirm button. An intent is read once and then forgotten, so opening
 * the panel by hand afterwards does not silently inherit it. */
function applyPanelIntent() {
  const intent = state.intent;
  state.intent = null;
  if (!intent) return;
  const note = ui("panel-intent");

  // The page the intent came from must be the page in front of us, and the
  // form must not have changed since the operator clicked.
  if (intent.tabId !== state.tabId ||
      intent.origin !== state.detection?.origin ||
      intent.fingerprint !== state.detection?.fingerprint) {
    note.textContent = "The page changed after you asked SCANER to fill, so "
      + "nothing was pre-selected. Choose the fields here.";
    show("panel-intent", true);
    return;
  }

  const fields = state.detection.fields || [];
  if (intent.mode === "all") {
    for (const f of fields) if (bulkEligible(f)) state.selected.add(f.key);
    note.textContent = `${state.selected.size} matched field(s) selected, `
      + "from the page.";
  } else {
    const field = fields.find((f) => f.key === intent.key);
    if (field && bulkEligible(field)) {
      state.selected.add(field.key);
      note.textContent = `Selected from the page: ${field.label
        || field.target}.`;
    } else {
      note.textContent = "That field has no confident, eligible match, so it "
        + "was not pre-selected.";
    }
  }
  show("panel-intent", true);
  renderFields();
}

/** Fields that can take part in a bulk action. */
function bulkEligible(field) {
  return Boolean(field.sourceKey) && !field.blocked && !field.ambiguous &&
    field.supported && field.confidence >= 0.8 &&
    sourceKeyState(field.sourceKey)?.eligible;
}

/* Whether a SCANER field belongs to a document instance rather than to the
   person. Read from the profile's own metadata, not guessed from the key. */
function documentScoped(key) {
  if (!key) return false;
  const known = sourceKeyState(key);
  return Boolean(known && (known.scope === "document" ||
                           known.document_instance));
}

function sourceKeyState(key) {
  return (state.profileDetail?.fields || []).find((f) => f.field_key === key);
}

function renderFields() {
  const host = ui("field-table");
  clear(host);
  const fields = state.detection?.fields || [];
  if (fields.length === 0) {
    host.appendChild(el("p", "No form controls found on this page.", "empty"));
    show("bulk-actions", false);
    return;
  }

  const table = document.createElement("table");
  const head = document.createElement("tr");
  for (const title of ["", "Field on page", "SCANER field", "Match", "Source"]) {
    head.appendChild(el("th", title));
  }
  table.appendChild(head);

  for (const field of fields) {
    const row = document.createElement("tr");

    // Selection
    const pick = document.createElement("td");
    if (field.sourceKey && !field.blocked && field.supported) {
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = state.selected.has(field.key);
      box.onchange = () => {
        if (box.checked) state.selected.add(field.key);
        else state.selected.delete(field.key);
      };
      pick.appendChild(box);
    }
    // No chooser here any more: correction lives in the SCANER field column,
    // on every fillable row rather than only on a declared tie.
    row.appendChild(pick);

    // Page field
    const target = document.createElement("td");
    target.className = "target";
    target.appendChild(el("div", field.label || field.target));
    target.appendChild(el("div",
      `${field.target} · ${field.fieldType}` +
      (field.hasValue ? " · already has a value" : "") +
      (field.supported ? "" : " · not fillable"), "provenance"));
    row.appendChild(target);

    // SCANER field -- and the place a person corrects it.
    //
    // This used to be plain text, with a chooser offered only where the
    // matcher had declared a two-way tie. That left the commonest case
    // uncorrectable: a control labelled only "Name" gets a weak match, no tie
    // is declared, and the operator could accept the guess or ignore the row,
    // but not say what the field actually is. Section 4 asks for explicit
    // user correction, so the control is present on every field a person is
    // allowed to fill.
    const cell = document.createElement("td");
    if (field.blocked || !field.supported) {
      cell.appendChild(el("span", field.sourceKey || "—"));
    } else {
      const choose = document.createElement("select");
      choose.className = "source-choice";
      choose.setAttribute("aria-label",
        `SCANER field for ${field.label || field.target}`);
      const none = el("option",
        field.sourceKey ? "— none —" : "choose…");
      none.value = "";
      choose.appendChild(none);

      // Everything this person actually holds, plus whatever the matcher
      // suggested, so a suggestion is never lost from the list.
      const available = new Set((state.profileDetail?.fields || [])
        .map((f) => f.field_key));
      for (const candidate of field.candidates || []) available.add(candidate);
      if (field.sourceKey) available.add(field.sourceKey);

      for (const key of [...available].sort()) {
        const known = sourceKeyState(key);
        const option = el("option",
          known && !known.eligible ? `${key} (not eligible)` : key);
        option.value = key;
        if (known && !known.eligible) option.disabled = true;
        choose.appendChild(option);
      }
      choose.value = field.sourceKey || "";
      choose.onchange = () => {
        field.sourceKey = choose.value || null;
        field.ambiguous = false;
        field.confidence = choose.value ? 0.97 : 0;
        field.basis = "chosen by you";
        state.selected.delete(field.key);
        if (choose.value) rememberCorrection(field);
        renderFields();
      };
      cell.appendChild(choose);
    }
    row.appendChild(cell);

    // Match
    const match = document.createElement("td");
    match.appendChild(confidenceBadge(field));
    match.appendChild(el("div",
      field.blocked ? field.blockedExplanation : field.basis, "provenance"));
    row.appendChild(match);

    // Provenance from the profile
    const source = document.createElement("td");
    const known = field.sourceKey ? sourceKeyState(field.sourceKey) : null;
    if (!field.sourceKey) {
      source.appendChild(el("span", "—"));
    } else if (!known) {
      source.appendChild(el("span", "not held for this person", "provenance"));
    } else {
      const instance = known.document_instance;
      source.appendChild(el("div", instance
        ? (instance.document_title || instance.document_type || "document")
        : "person-level field"));
      source.appendChild(el("div", known.eligible
        ? (known.human_verified ? "verified · eligible" : "eligible")
        : `not eligible: ${(known.reasons || []).join(", ") || "unknown"}`,
        "provenance"));
    }
    row.appendChild(source);

    table.appendChild(row);
  }

  host.appendChild(table);
  show("bulk-actions", true);
}

/* Corrections this operator has already made on this site.
 *
 * A remembered mapping is a matching hint, never a permission. It is applied
 * only to a control the matcher left unresolved or matched weakly, it is
 * shown as remembered so the operator can see where it came from, and it is
 * still subject to the field policy and to the server's own decision at
 * preview and at confirm. A mapping cannot make a blocked field fillable, and
 * it carries no value -- only which control the operator said corresponds to
 * which SCANER field.
 */
async function applyRememberedMappings(detection) {
  const { record } = await send({ type: "site-mappings",
                                  origin: detection.origin });
  state.siteMappings = record || null;
  const entries = (record && record.entries) || {};
  let applied = 0;

  for (const field of detection.fields || []) {
    const remembered = entries[field.key];
    if (!remembered) continue;
    // Never over a blocked or unsupported control, and never over a match the
    // matcher is already confident about: the operator's past correction
    // settles ambiguity, it does not overrule present evidence.
    if (field.blocked || !field.supported) continue;
    if (field.sourceKey && field.confidence >= 0.9) continue;
    field.sourceKey = remembered.sourceKey;
    field.ambiguous = false;
    field.confidence = 0.97;
    field.basis = "remembered from your earlier correction on this site";
    field.remembered = true;
    applied += 1;
  }

  const note = ui("remembered");
  if (applied) {
    note.textContent = `${applied} field(s) matched from corrections you made `
      + `on this site earlier (version ${record.version}).`;
    show("remembered", true);
    show("forget-mappings", true);
  } else {
    show("remembered", Boolean(Object.keys(entries).length));
    if (Object.keys(entries).length) {
      note.textContent = "Corrections saved for this site did not apply to "
        + "any field on this page.";
    }
    show("forget-mappings", Boolean(Object.keys(entries).length));
  }
  return applied;
}

async function rememberCorrection(field) {
  if (!state.detection || !field.sourceKey) return;
  const result = await send({
    type: "remember-mapping",
    origin: state.detection.origin,
    controlKey: field.key,
    sourceKey: field.sourceKey,
    policyVersion: (state.policy && state.policy.policy_version) || "",
  });
  if (result && result.saved) {
    const note = ui("remembered");
    note.textContent = `Saved for this site: "${field.label || field.target}" `
      + `means ${field.sourceKey}. Version ${result.version}.`;
    show("remembered", true);
    show("forget-mappings", true);
  }
}

/* --------------------------------------------------------------- preview */

function planFor(fields) {
  const overwrite = ui("allow-overwrite").checked;
  return fields.map((field) => ({
    key: field.key,
    target: field.target,
    source_key: field.sourceKey,
    label: field.label,
    field_type: field.fieldType,
    overwrite: overwrite || !field.hasValue,
    link_id: documentScoped(field.sourceKey) ? state.instanceChoice : "",
  }));
}

async function doPreview(which) {
  const all = state.detection?.fields || [];
  let chosen;

  if (which === "all") {
    chosen = all.filter(bulkEligible);
    if (!state.detection.policyLoaded) {
      return showPreviewMessage(
        "Bulk fill is disabled while the field-safety policy is unavailable.");
    }
  } else {
    chosen = all.filter((f) => state.selected.has(f.key) &&
      f.sourceKey && !f.blocked && f.supported);
  }

  if (chosen.length === 0) {
    return showPreviewMessage(which === "all"
      ? "No field on this page has a confident, eligible match."
      : "No fields are selected.");
  }

  const plan = planFor(chosen);
  const mappings = plan.map((p) => ({
    target: p.target,
    source_key: p.source_key,
    label: p.label,
    field_type: p.field_type,
    // Only a document-scoped field has an instance to choose, and only the
    // operator's explicit choice is sent. An empty link_id leaves the
    // decision where it belongs: with the server, which refuses ambiguity.
    ...(p.link_id ? { link_id: p.link_id } : {}),
  }));

  const result = await send({
    type: "preview",
    profileId: state.profile.id,
    profileVersion: state.profile.version,
    mappings,
    plan,
    origin: state.detection.origin,
    href: state.detection.href,
    fingerprint: state.detection.fingerprint,
    tabId: state.tabId,
    frameId: state.frameId,
  });

  if (result.error) {
    return showPreviewMessage(`${result.error}: ${result.hint ||
      result.detail || ""}`);
  }

  state.previewed = { plan, result };
  renderPreview(result, plan);
}

function showPreviewMessage(text) {
  const host = ui("preview-table");
  clear(host);
  host.appendChild(el("p", text, "empty"));
  show("confirm-row", false);
}

/* One proposed value's source, in words.

   "person-level" and a named document are genuinely different things, and an
   operator cannot judge a passport number without knowing which passport it
   came from. */
function sourceCell(where) {
  const cell = document.createElement("td");
  if (!where) {
    cell.appendChild(el("span", "source not reported", "provenance"));
    return cell;
  }
  if (!where.link_id) {
    cell.appendChild(el("div", "person-level"));
    cell.appendChild(el("div", "held on the person, not on a document",
                        "provenance"));
    return cell;
  }
  cell.appendChild(el("div", where.document_title
    || where.document_type || "document"));
  const detail = [where.document_type, where.role, where.state]
    .filter(Boolean).join(" · ");
  cell.appendChild(el("div", detail, "provenance"));
  return cell;
}

/* A refusal the operator can act on.

   "multiple_document_instances" with a list of identifiers is not something
   anyone can act on; the same refusal with the documents named, and a
   sentence saying where to choose, is. */
function blockedLine(b) {
  const reason = b.category || b.reason;
  if (Array.isArray(b.choices) && b.choices.length) {
    const named = b.choices.map((c) =>
      `${c.document_title || c.document_type || c.link_id} (${c.state})`)
      .join(", ");
    return `${b.target}: ${reason} — ${named}. Choose one under `
      + "\u201cDocument instance\u201d above and preview again.";
  }
  if (b.instance) {
    return `${b.target}: ${reason} — `
      + `${b.instance.document_title || b.instance.document_type} is `
      + `${b.instance.state}, so its fields are not eligible.`;
  }
  return `${b.target}: ${reason} — ${
    Array.isArray(b.explanation) ? b.explanation.join(", ")
      : (b.explanation || "")}`;
}

function renderPreview(result, plan) {
  const host = ui("preview-table");
  clear(host);

  const proposed = Object.entries(result.proposed || {});
  if (proposed.length) {
    const table = document.createElement("table");
    const head = document.createElement("tr");
    for (const t of ["Field", "Value to be filled", "From", "Existing value"]) {
      head.appendChild(el("th", t));
    }
    table.appendChild(head);
    for (const [target, value] of proposed) {
      const decision = plan.find((p) => p.target === target);
      const field = (state.detection.fields || [])
        .find((f) => f.key === decision?.key);
      const row = document.createElement("tr");
      row.appendChild(el("td", decision?.label || target, "target"));
      row.appendChild(el("td", value));
      // The operator approves values at this step, so this is the step that
      // has to say where each one came from -- naming the document the value
      // was read from, not its identifier (F-BRW-019).
      row.appendChild(sourceCell(
        (result.provenance_detail || {})[target]));
      row.appendChild(el("td", field?.hasValue
        ? (decision?.overwrite ? "will be replaced" : "kept — will skip")
        : "empty", "provenance"));
      table.appendChild(row);
    }
    host.appendChild(table);
  } else {
    host.appendChild(el("p", "Nothing is eligible to fill.", "empty"));
  }

  for (const [title, rows] of [
    ["Blocked", (result.blocked || []).map(blockedLine)],
    ["No value held", result.missing || []],
  ]) {
    if (!rows.length) continue;
    host.appendChild(el("h2", title));
    const list = document.createElement("ul");
    for (const line of rows) list.appendChild(el("li", line));
    host.appendChild(list);
  }

  const seconds = result.expires_in_seconds;
  if (seconds) {
    const note = ui("preview-countdown");
    note.textContent = `This preview expires in ${seconds} seconds and can be ` +
      "used once.";
    note.hidden = false;
  }
  show("confirm-row", proposed.length > 0);
}

async function discardPreview(reason) {
  if (!state.previewed) return;
  state.previewed = null;
  show("confirm-row", false);
  ui("preview-countdown").hidden = true;
  await send({ type: "discard-preview", reason });
}

/* --------------------------------------------------------------- confirm */

async function confirm() {
  ui("confirm").disabled = true;
  const response = await send({
    type: "confirm",
    tabId: state.tabId,
    origin: state.detection.origin,
  });
  ui("confirm").disabled = false;
  state.previewed = null;
  show("confirm-row", false);
  show("result-section", true);

  const host = ui("result-table");
  clear(host);

  if (response.error) {
    host.appendChild(el("p",
      `Nothing was filled — ${response.error}. ${response.hint ||
        response.detail || ""}`, "warn"));
    return;
  }

  const report = response.report || {};
  if (report.refused) {
    host.appendChild(el("p",
      `Nothing was filled — the page refused: ${report.refused}.`, "warn"));
    return;
  }

  const groups = [
    ["Filled", report.filled || []],
    ["Skipped", report.skipped || []],
    ["Blocked", (report.blocked || []).concat(response.blocked || [])],
    ["Failed", report.failed || []],
  ];
  for (const [title, rows] of groups) {
    host.appendChild(el("h2", `${title} (${rows.length})`));
    if (!rows.length) { host.appendChild(el("p", "none", "empty")); continue; }
    const list = document.createElement("ul");
    for (const row of rows) {
      const name = row.target || row;
      const why = row.reason || row.category || "";
      const item = el("li", why ? `${name} — ${why}` : String(name));
      // A filled field says which document it was filled from, so the record
      // on screen matches the record in the audit log.
      const where = (response.provenance || {})[row.target || row];
      if (title === "Filled" && where) {
        item.appendChild(el("div", where.link_id
          ? `from ${where.document_title || where.document_type
              || "a document"} · ${where.state}`
          : "from person-level fields", "provenance"));
      }
      list.appendChild(item);
    }
    host.appendChild(list);
  }
  host.appendChild(el("p",
    response.note || "SCANER never submits a form.", "hint"));

  // The page changed, so the detection everybody holds is stale.
  await detect();
}

/* ------------------------------------------------------------------ wire */

ui("forget-mappings").onclick = async () => {
  if (!state.detection) return;
  const result = await send({ type: "forget-mappings",
                              origin: state.detection.origin });
  ui("remembered").textContent = result.forgotten
    ? `Forgot ${result.fields} saved correction(s) for this site.`
    : "There was nothing saved for this site.";
  show("forget-mappings", false);
  await detect();
};

ui("profile-search").oninput = renderProfiles;
ui("detect").onclick = detect;
ui("select-matched").onclick = () => {
  for (const field of state.detection?.fields || []) {
    if (bulkEligible(field)) state.selected.add(field.key);
  }
  renderFields();
};
ui("select-none").onclick = () => { state.selected.clear(); renderFields(); };
ui("preview-selected").onclick = () => doPreview("selected");
ui("preview-all").onclick = () => doPreview("all");
ui("confirm").onclick = confirm;
ui("discard").onclick = () => {
  discardPreview("user_cancelled");
  showPreviewMessage("Preview discarded.");
};

/* Boot.
 *
 * The panel may have been opened by the operator (toolbar) or by their click
 * on the inline affordance in the page. In the second case an intent is
 * waiting; it is read here, before anything is detected, and applied when the
 * fields arrive. */
(async function start() {
  const { intent } = await send({ type: "panel-intent" });
  state.intent = intent || null;
  if (state.intent) {
    ui("panel-intent").textContent =
      "Opened from the page. Choose the person, then detect the fields: "
      + "SCANER will select what you asked for and show the proposal before "
      + "anything is filled.";
    show("panel-intent", true);
  }
  await refreshConnection();
})();
