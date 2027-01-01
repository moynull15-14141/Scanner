// GENERATED from src/shared/field-registry.json by src/shared/generate_field_artifacts.py. Do not edit: edit the registry and regenerate. A parity test fails if this file drifts.
// registry 1.0.0, digest 7e649fb570aad624
(function (root) {
  "use strict";
  root.ScanerFieldRegistry = {
  "aliases": {
    "address": [
      "address",
      "present address",
      "permanent address",
      "ঠিকানা",
      "বর্তমান ঠিকানা",
      "স্থায়ী ঠিকানা"
    ],
    "date_of_birth": [
      "date of birth",
      "dob",
      "birth date",
      "birthdate",
      "জন্ম তারিখ",
      "জন্মতারিখ"
    ],
    "document_number": [
      "passport number",
      "passport no",
      "document number",
      "document no",
      "nid number",
      "nid no",
      "national id",
      "id number",
      "id no",
      "পাসপোর্ট নম্বর",
      "জাতীয় পরিচয়পত্র নম্বর",
      "এনআইডি নম্বর",
      "পরিচয় নম্বর"
    ],
    "email": [
      "email",
      "e-mail",
      "email address",
      "ইমেইল"
    ],
    "expiry_date": [
      "date of expiry",
      "expiry date",
      "expiration date",
      "valid until",
      "expires",
      "মেয়াদ উত্তীর্ণের তারিখ",
      "মেয়াদ শেষ",
      "মেয়াদ"
    ],
    "father_name": [
      "father name",
      "father's name",
      "father",
      "পিতার নাম",
      "পিতা"
    ],
    "full_name": [
      "full name",
      "name",
      "applicant name",
      "name in full",
      "name as per passport",
      "পুরো নাম",
      "নাম",
      "আবেদনকারীর নাম",
      "পূর্ণ নাম"
    ],
    "given_names": [
      "given name",
      "given names",
      "first name",
      "forename",
      "নামের প্রথম অংশ",
      "প্রদত্ত নাম"
    ],
    "issue_date": [
      "date of issue",
      "issue date",
      "issued on",
      "ইস্যু তারিখ",
      "প্রদানের তারিখ"
    ],
    "issuing_authority": [
      "issuing authority",
      "authority",
      "issued by",
      "ইস্যুকারী কর্তৃপক্ষ"
    ],
    "middle_name": [
      "middle name",
      "মধ্য নাম"
    ],
    "mother_name": [
      "mother name",
      "mother's name",
      "mother",
      "মাতার নাম",
      "মাতা"
    ],
    "nationality": [
      "nationality",
      "citizenship",
      "জাতীয়তা",
      "নাগরিকত্ব"
    ],
    "phone": [
      "phone",
      "mobile",
      "telephone",
      "contact number",
      "ফোন",
      "মোবাইল"
    ],
    "place_of_birth": [
      "place of birth",
      "birth place",
      "জন্মস্থান"
    ],
    "place_of_issue": [
      "place of issue",
      "issued at",
      "ইস্যুর স্থান"
    ],
    "postal_code": [
      "postal code",
      "post code",
      "zip",
      "পোস্ট কোড"
    ],
    "sex": [
      "sex",
      "gender",
      "লিঙ্গ"
    ],
    "surname": [
      "surname",
      "last name",
      "family name",
      "পদবি",
      "নামের শেষ অংশ"
    ]
  },
  "autocomplete": {
    "additional-name": "middle_name",
    "address-line1": "address",
    "bday": "date_of_birth",
    "country": "nationality",
    "country-name": "nationality",
    "email": "email",
    "family-name": "surname",
    "given-name": "given_names",
    "name": "full_name",
    "postal-code": "postal_code",
    "sex": "sex",
    "street-address": "address",
    "tel": "phone",
    "tel-national": "phone"
  },
  "confidence": {
    "ambiguous": 0.4,
    "autocomplete": 0.99,
    "bulk_action_minimum": 0.8,
    "chosen_by_operator": 0.97,
    "exact_label": 0.95,
    "generic_alias_weight": 0.6,
    "non_label_signal_penalty": 0.05,
    "token_label": 0.85
  },
  "disqualifiers": {
    "address": [
      "email",
      "ip",
      "web",
      "url"
    ],
    "document_number": [
      "phone",
      "mobile",
      "account",
      "invoice",
      "reference no"
    ],
    "full_name": [
      "company",
      "organisation",
      "organization",
      "employer",
      "business",
      "bank",
      "user",
      "nick",
      "file",
      "brand",
      "institution",
      "school",
      "university",
      "hospital",
      "agent",
      "hotel",
      "প্রতিষ্ঠান"
    ],
    "given_names": [
      "company",
      "user",
      "nick"
    ],
    "phone": [
      "fax"
    ],
    "surname": [
      "company",
      "user",
      "nick"
    ]
  },
  "documentTypes": {
    "document_number": [
      "passport_like",
      "nid_like",
      "birth_certificate",
      "driving_licence",
      "generic"
    ],
    "expiry_date": [
      "passport_like",
      "driving_licence",
      "generic"
    ],
    "issue_date": [
      "passport_like",
      "driving_licence",
      "birth_certificate",
      "generic"
    ],
    "issuing_authority": [
      "passport_like",
      "driving_licence",
      "birth_certificate",
      "generic"
    ],
    "place_of_issue": [
      "passport_like",
      "driving_licence",
      "generic"
    ]
  },
  "genericAliases": [
    "name",
    "number",
    "date",
    "id",
    "no",
    "নাম",
    "নম্বর",
    "তারিখ"
  ],
  "levels": {
    "address": "person",
    "date_of_birth": "person",
    "document_number": "document",
    "email": "person",
    "expiry_date": "document",
    "father_name": "person",
    "full_name": "person",
    "given_names": "person",
    "issue_date": "document",
    "issuing_authority": "document",
    "middle_name": "person",
    "mother_name": "person",
    "nationality": "person",
    "phone": "person",
    "place_of_birth": "person",
    "place_of_issue": "document",
    "postal_code": "person",
    "sex": "person",
    "surname": "person"
  },
  "registryVersion": "1.0.0",
  "types": {
    "address": "text",
    "date_of_birth": "date",
    "document_number": "identifier",
    "email": "text",
    "expiry_date": "date",
    "father_name": "text",
    "full_name": "text",
    "given_names": "text",
    "issue_date": "date",
    "issuing_authority": "text",
    "middle_name": "text",
    "mother_name": "text",
    "nationality": "text",
    "phone": "text",
    "place_of_birth": "text",
    "place_of_issue": "text",
    "postal_code": "text",
    "sex": "text",
    "surname": "text"
  }
};
  if (typeof module !== "undefined" && module.exports) {
    module.exports = root.ScanerFieldRegistry;
  }
})(typeof self !== "undefined" ? self : this);
