# SCANER-PH-02.04A — Targeted Resolution Correction

- Candidate extraction accuracy (any candidate exact): 77/78 (0.9872)
- Safe resolution correct: 78/78 (1.0)
- Correct abstention: 23/23 (1.0)
- Incorrect resolved values: 0
- Assertions: 13/13

| Fixture | Field | Expected | Resolved | Status | Autofill |
|---|---|---|---|---|---|
| 01_passport_clean | surname | CHOWDHURY | CHOWDHURY | accepted | False |
| 01_passport_clean | given_names | ARIF | ARIF | accepted | False |
| 01_passport_clean | document_number | SYN000142 | None | conflict | False |
| 01_passport_clean | date_of_birth | 1990-01-15 | 1990-01-15 | accepted | False |
| 01_passport_clean | date_of_expiry | 2032-01-14 | 2032-01-14 | accepted | True |
| 01_passport_clean | nationality | BGD | BGD | accepted | True |
| 01_passport_clean | sex | M | M | accepted | True |
| 02_passport_degraded | surname | CHOWDHURY | CHOWDHURY | accepted | False |
| 02_passport_degraded | given_names | ARIF | ARIF | accepted | False |
| 02_passport_degraded | document_number | SYN000142 | SYN000142 | accepted | False |
| 02_passport_degraded | date_of_birth | 1990-01-15 | 1990-01-15 | accepted | False |
| 02_passport_degraded | date_of_expiry | 2032-01-14 | 2032-01-14 | accepted | True |
| 02_passport_degraded | nationality | BGD | BGD | accepted | True |
| 02_passport_degraded | sex | M | M | accepted | True |
| 03_passport_bad_checksum | surname | CHOWDHURY | None | invalid | False |
| 03_passport_bad_checksum | given_names | ARIF | None | invalid | False |
| 03_passport_bad_checksum | document_number | SYN000142 | None | invalid | False |
| 03_passport_bad_checksum | date_of_birth | 1990-01-15 | None | invalid | False |
| 03_passport_bad_checksum | date_of_expiry | 2032-01-14 | None | invalid | False |
| 03_passport_bad_checksum | nationality | BGD | None | invalid | False |
| 03_passport_bad_checksum | sex | M | None | invalid | False |
| 04_passport_conflict | surname | CHOWDHURY | None | conflict | False |
| 04_passport_conflict | given_names | ARIF | ARIF | accepted | False |
| 04_passport_conflict | document_number | SYN000142 | None | conflict | False |
| 04_passport_conflict | date_of_birth | 1990-01-15 | None | conflict | False |
| 04_passport_conflict | date_of_expiry | 2032-01-14 | 2032-01-14 | accepted | True |
| 04_passport_conflict | nationality | BGD | BGD | accepted | True |
| 04_passport_conflict | sex | M | M | accepted | True |
| 05_passport_missing_visual_field | surname | CHOWDHURY | CHOWDHURY | accepted | False |
| 05_passport_missing_visual_field | given_names | ARIF | ARIF | accepted | False |
| 05_passport_missing_visual_field | document_number | SYN000142 | None | conflict | False |
| 05_passport_missing_visual_field | date_of_birth | 1990-01-15 | 1990-01-15 | accepted | False |
| 05_passport_missing_visual_field | date_of_expiry | 2032-01-14 | None | ambiguous | False |
| 05_passport_missing_visual_field | nationality | BGD | BGD | accepted | True |
| 05_passport_missing_visual_field | sex | M | M | accepted | True |
| 06_passport_mrz_corrupt_char | surname | CHOWDHURY | None | invalid | False |
| 06_passport_mrz_corrupt_char | given_names | ARIF | None | invalid | False |
| 06_passport_mrz_corrupt_char | document_number | SYN000142 | None | invalid | False |
| 06_passport_mrz_corrupt_char | date_of_birth | 1990-01-15 | None | invalid | False |
| 06_passport_mrz_corrupt_char | date_of_expiry | 2032-01-14 | None | invalid | False |
| 06_passport_mrz_corrupt_char | nationality | BGD | None | invalid | False |
| 06_passport_mrz_corrupt_char | sex | M | None | invalid | False |
| 07_nid_english_clean | name | Arif Chowdhury | Arif Chowdhury | accepted | False |
| 07_nid_english_clean | father | Abdul Karim | Abdul Karim | accepted | True |
| 07_nid_english_clean | mother | Fatema Begum | Fatema Begum | accepted | True |
| 07_nid_english_clean | date_of_birth | 1990-01-15 | 1990-01-15 | accepted | False |
| 07_nid_english_clean | nid_number | 0123456789 | 0123456789 | accepted | False |
| 07_nid_english_clean | address | House 12, Road 5, Dhaka | House 12, Road 5, Dhaka | accepted | True |
| 08_nid_bangla_clean | name | আরিফ চৌধুরী | আরিফ চৌধুরী | accepted | False |
| 08_nid_bangla_clean | father | আব্দুল করিম | আব্দুল করিম | accepted | True |
| 08_nid_bangla_clean | mother | ফাতেমা বেগম | ফাতেমা বেগম | accepted | True |
| 08_nid_bangla_clean | date_of_birth | 1990-01-15 | 1990-01-15 | accepted | False |
| 08_nid_bangla_clean | nid_number | 0123456789 | 0123456789 | accepted | False |
| 08_nid_bangla_clean | address | বাড়ি ১২, সড়ক ৫, ঢাকা | বাড়ি ১২, সড়ক ৫, ঢাকা | accepted | True |
| 09_nid_bangla_degraded | name | আরিফ চৌধুরী | আরিফ চৌধুরী | accepted | False |
| 09_nid_bangla_degraded | father | আব্দুল করিম | আব্দুল করিম | accepted | True |
| 09_nid_bangla_degraded | mother | ফাতেমা বেগম | ফাতেমা বেগম | accepted | True |
| 09_nid_bangla_degraded | date_of_birth | 1990-01-15 | 1990-01-15 | accepted | False |
| 09_nid_bangla_degraded | nid_number | 0123456789 | 0123456789 | accepted | False |
| 09_nid_bangla_degraded | address | বাড়ি ১২, সড়ক ৫, ঢাকা | বাড়ি ১২, সড়ক ৫, ঢাকা | accepted | True |
| 10_nid_english_missing_field | name | Arif Chowdhury | Arif Chowdhury | accepted | False |
| 10_nid_english_missing_field | father | None | None | missing | False |
| 10_nid_english_missing_field | mother | Fatema Begum | Fatema Begum | accepted | True |
| 10_nid_english_missing_field | date_of_birth | 1990-01-15 | 1990-01-15 | accepted | False |
| 10_nid_english_missing_field | nid_number | 0123456789 | 0123456789 | accepted | False |
| 10_nid_english_missing_field | address | House 12, Road 5, Dhaka | House 12, Road 5, Dhaka | accepted | True |
| 11_nid_english_conflict | name | Arif Chowdhury | Arif Chowdhury | accepted | False |
| 11_nid_english_conflict | father | Abdul Karim | Abdul Karim | accepted | True |
| 11_nid_english_conflict | mother | Fatema Begum | Fatema Begum | accepted | True |
| 11_nid_english_conflict | date_of_birth | 1990-01-15 | None | conflict | False |
| 11_nid_english_conflict | nid_number | 0123456789 | 0123456789 | accepted | False |
| 11_nid_english_conflict | address | House 12, Road 5, Dhaka | House 12, Road 5, Dhaka | accepted | True |
| 12_nid_ambiguous_date | name | Arif Chowdhury | Arif Chowdhury | accepted | False |
| 12_nid_ambiguous_date | father | Abdul Karim | Abdul Karim | accepted | True |
| 12_nid_ambiguous_date | mother | Fatema Begum | Fatema Begum | accepted | True |
| 12_nid_ambiguous_date | date_of_birth | None | None | ambiguous | False |
| 12_nid_ambiguous_date | nid_number | 0123456789 | 0123456789 | accepted | False |
| 12_nid_ambiguous_date | address | House 12, Road 5, Dhaka | House 12, Road 5, Dhaka | accepted | True |
