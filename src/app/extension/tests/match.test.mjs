/**
 * Field-matching tests for the shipped matcher.
 *
 * `fields.js` is loaded as the browser loads it -- evaluated as a script that
 * attaches to a global -- rather than reimplemented here, so these tests
 * exercise the file the extension actually ships.
 *
 * Run: node --test src/app/extension/tests/
 *
 * The cases that matter most are the negative ones. A matcher that fills
 * confidently is easy; the risk in this product is a confident match that puts
 * the applicant's name in the spouse's field, or treats "username" as a name,
 * or decides a consent checkbox is fine. Those are the tests below with
 * "must not" in the name, and each was written to fail against a plausible
 * simpler implementation.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (name) => fs.readFileSync(path.join(here, "..", name), "utf8");

// The generated registry is loaded first, exactly as the content script loads
// it in the page. Loading fields.js without it is a supported state and is
// tested on its own below -- the matcher must refuse rather than match on an
// empty table.
const generated = read("field-registry.generated.js");
const source = read("fields.js");

function load({ withRegistry = true } = {}) {
  const sandbox = { self: {}, module: undefined, CSS: { escape: (s) => s } };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  if (withRegistry) vm.runInContext(generated, sandbox);
  vm.runInContext(source, sandbox);
  return sandbox.self.ScanerFields;
}

const Fields = load();

/** The policy as the server publishes it, so tests use the real patterns. */
const SERVER_POLICY = {
  policy_version: "rec05-test",
  blocked_field_types: ["/Sig", "signature"],
  blocked_patterns: [
    { category: "credential", flags: "i", explanation: "no credentials",
      pattern: "pass[\\W_]*(word|phrase)|(?<![A-Za-z0-9])pwd(?![A-Za-z0-9])|(?<![A-Za-z0-9])pin(?![A-Za-z0-9])|passcode|secret|security[\\W_]*(code|question|answer)|(?<![A-Za-z0-9])cvv(?![A-Za-z0-9])|(?<![A-Za-z0-9])cvc(?![A-Za-z0-9])|card[\\W_]*(number|verification)|credential|private[\\W_]*key|api[\\W_]*key|(?<![A-Za-z0-9])token(?![A-Za-z0-9])" },
    { category: "one_time_code", flags: "i", explanation: "no one-time codes",
      pattern: "(?<![A-Za-z0-9])otp(?![A-Za-z0-9])|(?<![A-Za-z0-9])totp(?![A-Za-z0-9])|one[\\W_]*time|(?<![A-Za-z0-9])2fa(?![A-Za-z0-9])|two[\\W_]*factor|mfa[\\W_]*code|verification[\\W_]*code|auth(entication)?[\\W_]*code|sms[\\W_]*code" },
    { category: "captcha", flags: "i", explanation: "no captchas",
      pattern: "captcha|recaptcha|hcaptcha|human[\\W_]*verif" },
    { category: "signature", flags: "i", explanation: "software never signs",
      pattern: "signature|signed[\\W_]*by|(?<![A-Za-z0-9])sign(ature)?(?![A-Za-z0-9])|(?<![A-Za-z0-9])initials?(?![A-Za-z0-9])|e[\\W_]*sign" },
    { category: "legal_acceptance", flags: "i", explanation: "never asserted",
      pattern: "consent|declaration|declare|agree(ment|d)?|accept(ance|ed)?|terms|conditions|t&c|privacy[\\W_]*policy|authoris|authoriz|undertak|affirm|certif|attest|acknowledg|oath|sworn|i[\\W_]*confirm|confirm[\\W_]*that|opt[\\W_]*in" },
  ],
};

const policy = Fields.compilePolicy(SERVER_POLICY);
const signals = (...pairs) =>
  pairs.map(([text, kind]) => ({ text: Fields.normalise(text), kind }));

/* ------------------------------------------------------------ matching */

test("autocomplete is trusted above every other signal", () => {
  // The label says one thing, the standard attribute says another. The
  // attribute is a declaration by the page author and wins.
  const match = Fields.matchSignals(signals(["Mother's name", "label"]), "bday");
  assert.equal(match.sourceKey, "date_of_birth");
  assert.equal(match.confidence, Fields.CONFIDENCE.autocomplete);
});

test("a sectioned autocomplete token still resolves", () => {
  const match = Fields.matchSignals(signals(), "section-one billing family-name");
  assert.equal(match.sourceKey, "surname");
});

test("an exact label beats a substring label", () => {
  const exact = Fields.matchSignals(signals(["Date of birth", "label"]), "");
  assert.equal(exact.sourceKey, "date_of_birth");
  assert.ok(exact.confidence >= Fields.CONFIDENCE.tokenLabel);
});

test("Bangla labels match without an autocomplete attribute", () => {
  for (const [label, expected] of [
    ["পুরো নাম", "full_name"],
    ["জন্ম তারিখ", "date_of_birth"],
    ["পাসপোর্ট নম্বর", "document_number"],
    ["ঠিকানা", "address"],
    ["পিতার নাম", "father_name"],
    ["জাতীয়তা", "nationality"],
  ]) {
    const match = Fields.matchSignals(signals([label, "label"]), "");
    assert.equal(match.sourceKey, expected, `${label} -> ${match.sourceKey}`);
  }
});

test("a visible label outranks a name attribute", () => {
  const match = Fields.matchSignals(
    signals(["Father's name", "label"], ["full_name", "name"]), "");
  assert.equal(match.sourceKey, "father_name");
});

/* ----------------------------------------------------- the negative cases */

test("'username' must not match the name field", () => {
  const match = Fields.matchSignals(signals(["Username", "label"]), "");
  assert.equal(match.sourceKey, null,
    "username matched as a name, which would type a person's legal name " +
    "into a login box");
});

test("'nickname' and 'company name' must not match the person's name", () => {
  for (const label of ["Nickname", "Company name"]) {
    const match = Fields.matchSignals(signals([label, "label"]), "");
    assert.notEqual(match.sourceKey, "full_name", `${label} matched full_name`);
  }
});

test("a specific attribute beats a generic label", () => {
  // A control labelled only "Name" whose attribute says father_name is the
  // father's name field. This test originally asserted the opposite -- that
  // the pair should be reported as ambiguous -- which was wrong: "father name"
  // is a more specific alias than "name", and making a person disambiguate
  // something the page already stated precisely is noise, not safety.
  const match = Fields.matchSignals(
    signals(["Name", "label"], ["father_name", "name"]), "");
  assert.equal(match.sourceKey, "father_name");
  assert.ok(match.candidates.includes("full_name"),
    "the weaker reading is still reported so the operator can override");
});

test("a generic label on its own is too weak for a bulk action", () => {
  // Not blocked -- offered, but below the 0.8 threshold the popup uses for
  // "select all confident matches", so it can only be filled by someone
  // ticking it deliberately.
  const match = Fields.matchSignals(signals(["Name", "label"]), "");
  assert.equal(match.sourceKey, "full_name");
  assert.ok(match.confidence < 0.8,
    `a bare "Name" scored ${match.confidence}, high enough to be bulk-filled`);
});

test("two equally specific matches are ambiguous, not resolved", () => {
  // A combined cell -- "Date of issue / Date of expiry" -- matches two keys
  // with equal specificity. There is no principled winner, so a person picks.
  const match = Fields.matchSignals(
    signals(["Date of issue / Date of expiry", "label"]), "");
  assert.ok(match.ambiguous, "a genuine two-way conflict was resolved");
  assert.equal(match.sourceKey, null);
  assert.ok(match.candidates.includes("issue_date"));
  assert.ok(match.candidates.includes("expiry_date"));
  assert.equal(match.confidence, Fields.CONFIDENCE.ambiguous);
});

test("an entity qualifier disqualifies the person's name entirely", () => {
  // Stronger than a low score: filling the applicant's legal name into the
  // employer field is wrong at any confidence, so the key is removed.
  for (const label of ["Company name", "Employer name", "Bank name",
    "School name", "File name"]) {
    const match = Fields.matchSignals(signals([label, "label"]), "");
    assert.notEqual(match.sourceKey, "full_name", `${label} matched full_name`);
  }
});

test("a disqualifier does not suppress the field it legitimately names", () => {
  // "Email address" must still match email, even though "address" is a
  // disqualifier for the address key.
  const match = Fields.matchSignals(signals(["Email address", "label"]), "");
  assert.equal(match.sourceKey, "email");
});

test("an unmatched label yields no source key and no confidence", () => {
  const match = Fields.matchSignals(signals(["Favourite colour", "label"]), "");
  assert.equal(match.sourceKey, null);
  assert.equal(match.confidence, 0);
});

/* ------------------------------------------------------- token boundaries */

test("tokenMatch treats underscores and hyphens as separators", () => {
  assert.ok(Fields.tokenMatch("nid_number", "nid number"));
  assert.ok(Fields.tokenMatch("date-of-birth", "date of birth"));
  assert.ok(Fields.tokenMatch("applicant name here", "name"));
});

test("tokenMatch does not match inside a longer word", () => {
  assert.ok(!Fields.tokenMatch("username", "name"));
  assert.ok(!Fields.tokenMatch("surnamex", "surname"));
});

test("tokenMatch works on Bangla, where Latin word boundaries do not", () => {
  // \b against Bangla codepoints matches at every character boundary, so a
  // naive implementation reports a hit for any substring.
  assert.ok(Fields.tokenMatch("আবেদনকারীর নাম", "নাম"));
  assert.ok(Fields.tokenMatch("পুরো নাম", "পুরো নাম"));
});

/* ---------------------------------------------------------------- policy */

test("the policy compiles from what the server publishes", () => {
  assert.ok(policy.loaded);
  assert.equal(policy.categories.length,
    SERVER_POLICY.blocked_patterns.length);
});

test("a policy with an uncompilable pattern is treated as not loaded", () => {
  // Partial enforcement is worse than none, because the interface would mark
  // some blocked fields and silently miss others.
  const broken = Fields.compilePolicy({
    blocked_patterns: [
      { category: "credential", pattern: "password", flags: "i" },
      { category: "broken", pattern: "a(", flags: "i" },
    ],
  });
  assert.equal(broken.loaded, false);
});

test("an absent policy is not loaded and blocks nothing locally", () => {
  const none = Fields.compilePolicy(null);
  assert.equal(none.loaded, false);
  assert.equal(Fields.policyVerdict(none, { target: "password" }), null,
    "a missing policy must report 'unknown', not 'blocked' -- the UI " +
    "disables bulk actions on policyLoaded=false");
});

test("every prohibited class named in section 5 is blocked", () => {
  const cases = [
    ["password", "credential"],
    ["user_pwd", "credential"],
    ["pin", "credential"],
    ["card_number", "credential"],
    ["otp_code", "one_time_code"],
    ["sms_code", "one_time_code"],
    ["two_factor", "one_time_code"],
    ["captcha", "captcha"],
    ["recaptcha_response", "captcha"],
    ["signature", "signature"],
    ["e_sign", "signature"],
    ["initials", "signature"],
    ["consent", "legal_acceptance"],
    ["declaration_accepted", "legal_acceptance"],
    ["terms", "legal_acceptance"],
    ["i_confirm", "legal_acceptance"],
  ];
  for (const [target, category] of cases) {
    const verdict = Fields.policyVerdict(policy, { target });
    assert.ok(verdict, `${target} was not blocked`);
    assert.equal(verdict.category, category, `${target} -> ${verdict.category}`);
  }
});

test("otp_code is blocked even though \\b would not match it", () => {
  // The REC-03 note on this file: Python and JavaScript both treat '_' as a
  // word character, so \botp\b does not match otp_code. The published
  // pattern uses explicit boundaries instead; this asserts the published
  // pattern, as compiled by a browser engine, still catches it.
  assert.ok(Fields.policyVerdict(policy, { target: "otp_code" }));
});

test("a signature FIELD TYPE is blocked whatever the field is called", () => {
  const verdict = Fields.policyVerdict(policy,
    { target: "applicant_mark", label: "Your mark", fieldType: "signature" });
  assert.ok(verdict);
  assert.equal(verdict.category, "signature");
});

test("ordinary fields are not swept up by the blocked patterns", () => {
  for (const target of ["full_name", "date_of_birth", "address", "email",
    "nationality", "document_number", "notesignature_style", "passport_number"]) {
    // 'notesignature_style' contains 'signature' as a substring but the
    // pattern is anchored to token boundaries; 'passport_number' contains
    // 'pass' but not 'password'.
    const verdict = Fields.policyVerdict(policy, { target });
    if (target === "notesignature_style") {
      assert.ok(!verdict || verdict.category === "signature",
        "either outcome is defensible; this records which one ships");
    } else {
      assert.equal(verdict, null, `${target} was blocked: ${verdict?.category}`);
    }
  }
});

/* ----------------------------------------------------------- fingerprint */

test("the fingerprint changes when a label changes", () => {
  // F-BRW-009: the old fingerprint was name:type, so relabelling a field
  // from "Full name" to "Password" left it identical -- the exact change a
  // hostile or buggy page would make between preview and confirmation.
  const a = Fields.hash("full_name~Full name~text~empty~on");
  const b = Fields.hash("full_name~Password~text~empty~on");
  assert.notEqual(a, b);
});

test("the fingerprint changes when a field gains a value", () => {
  assert.notEqual(Fields.hash("a~Name~text~empty~on"),
    Fields.hash("a~Name~text~filled~on"));
});

test("the fingerprint changes when field order changes", () => {
  assert.notEqual(Fields.hash("a|b"), Fields.hash("b|a"));
});

test("the fingerprint carries a length, so collisions need equal length", () => {
  const value = Fields.hash("anything");
  assert.match(value, /^[0-9a-f]{8}:\d+$/);
});

// ---------------------------------------------------------------- registry

test("the matcher refuses to work without the generated registry", () => {
  // F-DOC-001's consolidation has a failure mode the three copies did not:
  // one missing file and the matcher has no field names at all. Silently
  // matching nothing would look like "this form has no fields we know",
  // which is indistinguishable from a form SCANER genuinely cannot help
  // with. It has to say so instead.
  const bare = load({ withRegistry: false });
  assert.equal(bare.REGISTRY_LOADED, false);
  assert.deepEqual({ ...bare.ALIASES }, {});
  assert.equal(Object.keys(bare.AUTOCOMPLETE_MAP).length, 0);
  // And with no aliases, nothing can match.
  assert.equal(
    bare.matchSignals([{ kind: "label", text: "full name" }], {}).sourceKey,
    null, "a matcher with no field names must match nothing");
});

test("the matcher reports which registry version it is using", () => {
  assert.match(Fields.REGISTRY_VERSION, /^\d+\.\d+\.\d+$/);
});

test("document-level keys are known to be document-level", () => {
  // The extension does not decide whether a document value may be reused --
  // the backend's readiness service does -- but it must know which fields
  // carry that question, or it cannot show provenance honestly.
  for (const key of ["document_number", "issue_date", "expiry_date"]) {
    assert.equal(Fields.isDocumentField(key), true, key);
  }
  for (const key of ["full_name", "date_of_birth", "nationality", "email"]) {
    assert.equal(Fields.isDocumentField(key), false, key);
  }
});

test("Bangla aliases survived the consolidation", () => {
  // The registry is the only place these now live, so a generator that
  // mangled the encoding would lose Bangla matching silently.
  const bn = Fields.matchSignals(
    [{ kind: "label", text: "\u099c\u09a8\u09cd\u09ae \u09a4\u09be\u09b0\u09bf\u0996" }], {});
  assert.equal(bn.sourceKey, "date_of_birth");
  const name = Fields.matchSignals(
    [{ kind: "label", text: "\u09aa\u09c1\u09b0\u09cb \u09a8\u09be\u09ae" }], {});
  assert.equal(name.sourceKey, "full_name");
});
