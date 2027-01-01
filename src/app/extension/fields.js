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


  /**
   * Field definitions come from the canonical registry, not from here.
   *
   * REC-06 resolves F-DOC-001. Until this batch the aliases, the
   * autocomplete map, the generic-alias list, the disqualifiers and the
   * confidence tiers were written out in this file, again in the backend's
   * extraction vocabulary and a third time in the desktop adapter. Three
   * copies are three answers to "what is this field called", and nothing
   * made them agree.
   *
   * They now all derive from src/shared/field-registry.json. Python reads it
   * directly; this file cannot, because the matcher runs inside the page and
   * needs its table synchronously, so the same registry is generated into
   * field-registry.generated.js and loaded beside this script. A parity test
   * regenerates it and fails on any diff, which is what keeps the generated
   * copy a copy instead of a second source.
   *
   * If the generated module is missing, this module refuses to guess: every
   * table is empty, nothing matches, and the panel reports that the field
   * registry did not load. An autofill that silently forgets half its field
   * names is worse than one that says it is broken.
   */
  const REGISTRY = root.ScanerFieldRegistry || null;
  const REGISTRY_LOADED = Boolean(REGISTRY && REGISTRY.aliases);
  const REGISTRY_VERSION = REGISTRY_LOADED ? REGISTRY.registryVersion : "";

  const ALIASES = REGISTRY_LOADED ? REGISTRY.aliases : {};
  const AUTOCOMPLETE_MAP = REGISTRY_LOADED ? REGISTRY.autocomplete : {};
  const DISQUALIFIERS = REGISTRY_LOADED ? REGISTRY.disqualifiers : {};
  const GENERIC_ALIASES = new Set(
    REGISTRY_LOADED ? REGISTRY.genericAliases : []);
  const FIELD_LEVELS = REGISTRY_LOADED ? REGISTRY.levels : {};

  /** Controls that are never candidates, whatever they are called. */
  const UNSUPPORTED_INPUT_TYPES = new Set([
    "hidden", "file", "image", "submit", "reset", "button", "range", "color",
  ]);

  const CONFIDENCE = REGISTRY_LOADED ? {
    autocomplete: REGISTRY.confidence.autocomplete,
    exactLabel: REGISTRY.confidence.exact_label,
    tokenLabel: REGISTRY.confidence.token_label,
    ambiguous: REGISTRY.confidence.ambiguous,
    chosenByOperator: REGISTRY.confidence.chosen_by_operator,
    bulkMinimum: REGISTRY.confidence.bulk_action_minimum,
  } : {autocomplete: 0, exactLabel: 0, tokenLabel: 0, ambiguous: 0,
       chosenByOperator: 0, bulkMinimum: 1};

  const GENERIC_WEIGHT = REGISTRY_LOADED
    ? REGISTRY.confidence.generic_alias_weight : 0;
  const SIGNAL_PENALTY = REGISTRY_LOADED
    ? REGISTRY.confidence.non_label_signal_penalty : 0;

  /**
   * Whether a key belongs to one document instance rather than to the person.
   *
   * The panel uses this to show provenance honestly. The decision that
   * matters -- whether a document-level value may be reused at all -- is the
   * backend's, made in the shared readiness service, and the extension does
   * not get a vote.
   */
  function isDocumentField(key) {
    return FIELD_LEVELS[key] === "document";
  }


  function disqualified(key, signals) {
    const words = DISQUALIFIERS[key];
    if (!words) return false;
    return signals.some((signal) =>
      words.some((word) => signal.text.includes(word)));
  }

  /** Normalise a label for comparison without destroying Bangla text. */
  function normalise(text) {
    // NFC first: Bangla labels differ by composition alone often enough that
    // two strings that look identical on screen would otherwise not compare
    // equal. The desktop matcher normalises the same way, and a parity test
    // compares the two.
    return String(text || "").normalize("NFC")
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
          if (signal.kind !== "label") confidence -= SIGNAL_PENALTY;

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
      registryLoaded: REGISTRY_LOADED,
      registryVersion: REGISTRY_VERSION,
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
    GENERIC_ALIASES, DISQUALIFIERS, FIELD_LEVELS,
    REGISTRY_LOADED, REGISTRY_VERSION, isDocumentField,
    normalise, tokenMatch, signalsFor, isVisible, matchSignals,
    disqualified,
    compilePolicy, policyVerdict, controlKey, detect, hash,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = root.ScanerFields;
  }
})(typeof self !== "undefined" ? self : globalThis);
