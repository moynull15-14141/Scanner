# SCANER-PH-02.06 — Extension Measured Results

- Passed: 15/15
- Runtime: Node v24.22.1 + jsdom 25.0.1 (no Chrome/Edge in VM; manifest statically validated, logic runtime-tested on synthetic DOM)

- PASS manifest_mv3_minimal_permissions: ["activeTab","scripting","storage"]
- PASS plain_field_detection_and_mapping: {"full_name":"ready","date_of_birth":"ready","nid_number":"ready","address":"existing_value_needs_confirmation","service":"ready","consent":"ready"}
- PASS existing_value_flagged_not_silent: existing_value_needs_confirmation
- PASS password_and_otp_blocked: 
- PASS fill_requires_preview_confirmation: 
- PASS fill_text_date_dropdown_checkbox: filled=5
- PASS existing_value_not_overwritten_without_confirmation: 
- PASS form_not_submitted: 
- PASS overwrite_only_with_explicit_confirmation: 
- PASS unverified_critical_fields_blocked: blocked_unverified_critical,blocked_unverified_critical,blocked_unverified_critical
- PASS duplicate_name_fields_ambiguous: ready,ambiguous_needs_manual_mapping
- PASS dynamic_field_detected_after_mutation: 
- PASS manual_mapping_resolves_ambiguity: 
- PASS iframe_restriction_reported: [{"src":"https://example.invalid/frame","accessible":false,"note":"cross-origin/inaccessible: cannot fill"}]
- PASS react_controlled_input_native_setter: Arif Chowdhury
