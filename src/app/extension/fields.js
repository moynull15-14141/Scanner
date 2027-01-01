/**
 * SCANER field detection and semantic matching.
 *
 * Loaded into the page by the content script and imported directly by the
 * test runner, so the matching rules are exercised without a browser and the
 * thing tested is the thing that ships.
 *
 * Design rules, from REC-05 section 4:
 *
 *  - Never invent a value. This module proposes a *source key*; values come
 *    only from the backend's preview-then-confirm contract.
 *  - Never silently resolve an ambiguous match. When two different source keys
 *    both look right, the field is returned as ambiguous with its candidates
 *    and is excluded from every bulk action until a person picks one.
 *  - Never confuse people or document instances. This module does not choose a
 *    profile; it only maps controls to field keys within whichever profile the
 *    operator selected.
 *
 * The blocked-field rule is NOT defined here. It is fetched from
 * /api/v1/integration/policy and compiled at runtime, so the extension marks
 * fields with the same expressions the server enforces instead of a second
 * copy that drifts -- which is how F-SEC-007 happened. With no policy loaded
 * this module reports `policyLoaded: false` and the UI refuses bulk actions
 * rather than guessing.
 */
(function (root) {
  "use strict";

  /** autocomplete tokens are a standard, so they are the strongest signal. */
  const AUTOCOMPLETE_MAP = {
    "name": "full_name",
    "given-name": "given_names",
    "additional-name": "middle_name",
    "family-name": "surname",
    "bday": "date_of_birth",
    "email": "email",
    "tel": "phone",
    "tel-national": "phone",
    "country": "nationality",
    "country-name": "nationality",
    "street-address": "address",
    "address-line1": "address",
    "postal-code": "postal_code",
    "sex": "sex",
  };

  /**
   * Label aliases per source key, English and Bangla.
   *
   * Order matters only for reporting; matching tries exact, then whole-token,
   * and records the strongest hit. There is deliberately no substring rule --
   * see the note in the matching loop for the defect one caused.
   */
  const ALIASES = {
    full_name: ["full name", "name", "applicant name", "name in full",
      "name as per passport", "পুরো নাম", "নাম", "আবেদনকারীর নাম"],
    given_names: ["given name", "given names", "first name", "forename",
      "নামের প্রথম অংশ", "প্রদত্ত নাম"],
    middle_name: ["middle name", "মধ্য নাম"],
    surname: ["surname", "last name", "family name", "পদবি", "নামের শেষ অংশ"],
    date_of_birth: ["date of birth", "dob", "birth date", "birthdate",
      "জন্ম তারিখ", "জন্মতারিখ"],
    place_of_birth: ["place of birth", "birth place", "জন্মস্থান"],
    document_number: ["passport number", "passport no", "document number",
      "document no", "nid number", "national id", "id number",
      "পাসপোর্ট নম্বর", "জাতীয় পরিচয়পত্র নম্বর", "এনআইডি নম্বর"],
    issue_date: ["date of issue", "issue date", "issued on",
      "ইস্যু তারিখ", "প্রদানের তারিখ"],
    expiry_date: ["date of expiry", "expiry date", "expiration date",
      "valid until", "মেয়াদ উত্তীর্ণের তারিখ", "মেয়াদ শেষ"],
    nationality: ["nationality", "citizenship", "জাতীয়তা", "নাগরিকত্ব"],
    sex: ["sex", "gender", "লিঙ্গ"],
    father_name: ["father name", "father's name", "পিতার নাম"],
    mother_name: ["mother name", "mother's name", "মাতার নাম"],
    address: ["address", "present address", "permanent address",
      "ঠিকানা", "বর্তমান ঠিকানা", "স্থায়ী ঠিকানা"],
    postal_code: ["postal code", "post code", "zip", "পোস্ট কোড"],
    email: ["email", "e-mail", "email address", "ইমেইল"],
    phone: ["phone", "mobile", "telephone", "contact number",
      "ফোন", "মোবাইল"],
  };

  /** Controls that are never candidates, whatever they are called. */
  const UNSUPPORTED_INPUT_TYPES = new Set([
    "hidden", "file", "image", "submit", "reset", "button", "range", "color",
  ]);

  const CONFIDENCE = {
    autocomplete: 0.99,
    exactLabel: 0.95,
    tokenLabel: 0.85,
    ambiguous: 0.40,
  };

  /**
   * Aliases that are real but too generic to act on alone.
   *
   * "Name" is the commonest label on these forms and routinely means the
   * father, the spouse or the employer rather than the applicant. "Number"
   * and "Date" are worse. Treating them as strong evidence is how an autofill
   * types one person's legal name into another person's field, so they are
   * discounted: a control whose ONLY signal is a generic alias lands below the
   * threshold for bulk actions and has to be chosen by hand.
   *
   * This is a weight, not a block. "Full name" still matches strongly, and a
   * field named father_name labelled only "Name" resolves to father_name
   * because the specific alias outscores the generic one.
   */
  const GENERIC_ALIASES = new Set([
    "name", "number", "date", "id", "no", "নাম", "নম্বর", "তারিখ",
  ]);

  const GENERIC_WEIGHT = 0.6;

  /**
   * Words that disqualify a key outright, whatever else matched.
   *
   * "Company name" token-matches the generic alias "name", and discounting it
   * to 0.51 was not enough: a low-confidence suggestion to type the
   * applicant's legal name into the employer field is still a suggestion to
   * do something wrong. These labels name a different entity, not a weaker
   * signal about the same one, so the key is removed rather than demoted.
   */
  const DISQUALIFIERS = {
    full_name: ["company", "organisation", "organization", "employer",
      "business", "bank", "user", "nick", "file", "brand", "institution",
      "school", "university", "hospital", "agent", "hotel", "প্রতিষ্ঠান"],
    given_names: ["company", "user", "nick"],
    surname: ["company", "user", "nick"],
    address: ["email", "ip", "web", "url"],
    document_number: ["phone", "mobile", "account", "invoice", "reference no"],
    phone: ["fax"],
  };

  function disqualified(key, signals) {
    const words = DISQUALIFIERS[key];
    if (!words) return false;
    return signals.some((signal) =>
      words.some((word) => signal.text.includes(word)));
  }

  /** Normalise a label for comparison without destroying Bangla text. */
  function normalise(text) {
    return String(text || "")
      .replace(/[\u00a0\s]+/g, " ")
      .replace(/[*:?()\[\]]/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();
  }

  function tokenMatch(haystack, needle) {
    // Whole-token match where "name" does not match "username" and
    // "nid number" does match "nid_number". Latin word boundaries do not
    // apply to Bangla, so separators are matched explicitly instead of
    // relying on \b.
    const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
      .replace(/ /g, "[\\s_\\-]+");
    return new RegExp("(^|[^a-z0-9\\u0980-\\u09ff])" + escaped +
      "($|[^a-z0-9\\u0980-\\u09ff])", "i").test(haystack);
  }

  /** Every textual signal a control carries, strongest first. */
  function signalsFor(el, doc) {
    const signals = [];
    const push = (value, kind) => {
      const text = normalise(value);
      if (text) signals.push({ text, kind });
    };

    if (el.id) {
      const label = doc.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (label) push(label.textContent, "label");
    }
    const wrapping = el.closest ? el.closest("label") : null;
    if (wrapping) push(wrapping.textContent, "label");

    const labelledBy = el.getAttribute && el.getAttribute("aria-labelledby");
    if (labelledBy) {
      labelledBy.split(/\s+/).forEach((id) => {
        const node = doc.getElementById(id);
        if (node) push(node.textContent, "label");
      });
    }
    push(el.getAttribute && el.getAttribute("aria-label"), "label");
    push(el.placeholder, "placeholder");
    push(el.name, "name");
    push(el.id, "name");
    push(el.getAttribute && el.getAttribute("title"), "title");

    // A table cell or preceding text node is often the only label on older
    // government forms, which are exactly the forms this has to work on.
    const cell = el.closest ? el.closest("td") : null;
    if (cell && cell.previousElementSibling) {
      push(cell.previousElementSibling.textContent, "adjacent");
    }
    const previous = el.previousElementSibling;
    if (previous && !previous.querySelector?.("input, select, textarea")) {
      push(previous.textContent, "adjacent");
    }
    return signals;
  }

  /** Visible to a person, and therefore fillable by one. */
  function isVisible(el, win) {
    if (el.type && UNSUPPORTED_INPUT_TYPES.has(el.type)) return false;
    if (el.disabled || el.readOnly) return false;
    const style = win.getComputedStyle ? win.getComputedStyle(el) : null;
    if (style && (style.display === "none" || style.visibility === "hidden" ||
      style.opacity === "0")) return false;
    const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
    if (rect && rect.width === 0 && rect.height === 0) return false;
    return true;
  }

  /**
   * Match one control's signals to a source key.
   * Returns {sourceKey, confidence, basis, candidates, ambiguous}.
   */
  function matchSignals(signals, autocompleteToken) {
    const token = String(autocompleteToken || "").trim().toLowerCase();
    // autocomplete can be "section-x billing given-name"; the last token wins.
    const lastToken = token.split(/\s+/).pop();
    if (AUTOCOMPLETE_MAP[lastToken]) {
      return {
        sourceKey: AUTOCOMPLETE_MAP[lastToken],
        confidence: CONFIDENCE.autocomplete,
        basis: `autocomplete="${lastToken}"`,
        candidates: [AUTOCOMPLETE_MAP[lastToken]],
        ambiguous: false,
      };
    }

    const hits = new Map();   // sourceKey -> {confidence, basis}
    for (const signal of signals) {
      for (const [key, aliases] of Object.entries(ALIASES)) {
        for (const alias of aliases) {
          // Only exact and whole-token matches count. A blind substring rule
          // was tried and removed: "nickname" and "username" both contain
          // "name", so it matched a person's legal name onto a login box and
          // a nickname box with 0.70 confidence. Nothing a substring rule
          // catches is missed here, because tokenMatch already treats spaces,
          // underscores and hyphens as separators.
          let confidence = 0;
          let how = "";
          if (signal.text === alias) {
            confidence = CONFIDENCE.exactLabel; how = "exact";
          } else if (tokenMatch(signal.text, alias)) {
            confidence = CONFIDENCE.tokenLabel; how = "token";
          }
          if (!confidence) continue;
          if (disqualified(key, signals)) continue;

          // A generic alias is weak evidence however exactly it matched.
          if (GENERIC_ALIASES.has(alias)) confidence *= GENERIC_WEIGHT;
          // A name/id attribute is weaker evidence than a visible label.
          if (signal.kind !== "label") confidence -= 0.05;

          const existing = hits.get(key);
          if (!existing || confidence > existing.confidence) {
            hits.set(key, {
              confidence,
              basis: `${how} match on ${signal.kind} "${signal.text}"`,
            });
          }
        }
      }
    }

    if (hits.size === 0) {
      return { sourceKey: null, confidence: 0, basis: "no match",
        candidates: [], ambiguous: false };
    }

    const ranked = [...hits.entries()]
      .sort((a, b) => b[1].confidence - a[1].confidence);
    const [bestKey, best] = ranked[0];

    // Two different source keys matched about equally well. "Name" on a form
    // that also has "Father's name" is the everyday case, and guessing picks
    // the wrong person's data. Section 4: low-confidence and conflicting
    // matches must require manual selection.
    const contenders = ranked.filter(
      ([, hit]) => best.confidence - hit.confidence < 0.1);
    if (contenders.length > 1) {
      return {
        sourceKey: null,
        confidence: CONFIDENCE.ambiguous,
        basis: "several fields match equally well",
        candidates: contenders.map(([key]) => key),
        ambiguous: true,
      };
    }

    return {
      sourceKey: bestKey,
      confidence: Number(best.confidence.toFixed(2)),
      basis: best.basis,
      candidates: ranked.map(([key]) => key),
      ambiguous: false,
    };
  }

  /** Compile the server's published policy. Advisory; the server decides. */
  function compilePolicy(policy) {
    const patterns = (policy && policy.blocked_patterns) || [];
    const compiled = [];
    for (const entry of patterns) {
      try {
        compiled.push({
          category: entry.category,
          explanation: entry.explanation,
          regex: new RegExp(entry.pattern, entry.flags || "i"),
        });
      } catch (err) {
        // An expression this browser cannot compile must not silently become
        // "nothing is blocked". It is dropped and reported, and the caller
        // treats a partial policy as no policy.
        compiled.push({ category: entry.category, broken: true });
      }
    }
    const usable = compiled.filter((c) => !c.broken);
    return {
      loaded: patterns.length > 0 && usable.length === patterns.length,
      categories: usable,
      blockedTypes: new Set((policy && policy.blocked_field_types) || []),
      version: (policy && policy.policy_version) || "",
    };
  }

  function policyVerdict(compiled, { target, label, fieldType }) {
    if (!compiled || !compiled.loaded) return null;
    if (fieldType && compiled.blockedTypes.has(fieldType)) {
      return { category: "signature",
        explanation: "Signature field; software never signs." };
    }
    const haystack = [target, label, fieldType].filter(Boolean).join(" ");
    for (const entry of compiled.categories) {
      if (entry.regex.test(haystack)) {
        return { category: entry.category, explanation: entry.explanation };
      }
    }
    return null;
  }

  /**
   * A stable identifier for one control.
   *
   * F-BRW-009: the old fingerprint was `name:type` joined across fields, so
   * two different controls both called "" (unnamed) were indistinguishable,
   * and a form whose fields kept their names while their labels, order or
   * count changed produced the same fingerprint. The binding is what stops a
   * value approved for one field being written into another, so it has to
   * change when anything a person was shown changes.
   */
  function controlKey(el, index) {
    return [
      el.tagName,
      el.type || "",
      el.name || "",
      el.id || "",
      index,
    ].join(":");
  }

  function detect(doc, win, compiledPolicy) {
    const controls = Array.from(
      doc.querySelectorAll("input, select, textarea"));
    const fields = [];
    const parts = [];

    controls.forEach((el, index) => {
      const supported = isVisible(el, win);
      const signals = signalsFor(el, doc);
      const label = signals.find((s) => s.kind === "label")?.text ||
        signals[0]?.text || "";
      const match = supported
        ? matchSignals(signals, el.getAttribute("autocomplete"))
        : { sourceKey: null, confidence: 0, basis: "unsupported control",
            candidates: [], ambiguous: false };

      const target = el.name || el.id || `control_${index}`;
      const fieldType = el.tagName === "SELECT" ? "select"
        : el.tagName === "TEXTAREA" ? "textarea" : (el.type || "text");
      const blocked = policyVerdict(compiledPolicy,
        { target, label, fieldType });

      const options = el.tagName === "SELECT"
        ? Array.from(el.options).map((o) => ({ value: o.value,
            label: normalise(o.textContent) }))
        : null;

      fields.push({
        key: controlKey(el, index),
        index,
        target,
        label,
        fieldType,
        supported,
        sourceKey: match.sourceKey,
        confidence: match.confidence,
        basis: match.basis,
        candidates: match.candidates,
        ambiguous: match.ambiguous,
        blocked: Boolean(blocked),
        blockedCategory: blocked ? blocked.category : null,
        blockedExplanation: blocked ? blocked.explanation : null,
        hasValue: Boolean(el.value) &&
          !(el.type === "checkbox" || el.type === "radio"),
        checked: el.type === "checkbox" || el.type === "radio"
          ? Boolean(el.checked) : null,
        options,
      });
      // Everything a person could have seen about this control goes into the
      // fingerprint, including its label and whether it already held a value.
      parts.push([controlKey(el, index), label, fieldType,
        el.value ? "filled" : "empty", supported ? "on" : "off"].join("~"));
    });

    return {
      fields,
      fingerprint: hash(parts.join("|")),
      controlCount: controls.length,
      origin: win.location.origin,
      href: win.location.href.split("#")[0],
      policyLoaded: Boolean(compiledPolicy && compiledPolicy.loaded),
      policyVersion: compiledPolicy ? compiledPolicy.version : "",
    };
  }

  /** FNV-1a. Not a security primitive: the server's binding hash is. */
  function hash(text) {
    let h = 0x811c9dc5;
    for (let i = 0; i < text.length; i += 1) {
      h ^= text.charCodeAt(i);
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return ("0000000" + h.toString(16)).slice(-8) + ":" + text.length;
  }

  root.ScanerFields = {
    ALIASES, AUTOCOMPLETE_MAP, CONFIDENCE, UNSUPPORTED_INPUT_TYPES,
    GENERIC_ALIASES, DISQUALIFIERS,
    normalise, tokenMatch, signalsFor, isVisible, matchSignals,
    disqualified,
    compilePolicy, policyVerdict, controlKey, detect, hash,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = root.ScanerFields;
  }
})(typeof self !== "undefined" ? self : globalThis);
