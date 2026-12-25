# SCANER-PH-02.05 — PDF Measured Results

- Passed: 15/15
- Source images unchanged: True

- PASS image_to_a4_portrait (0.516s): {"page_size_pt": [595.3, 841.9], "margin_pt": 36, "placed_rect_pt": [36.0, 50.9, 523.3, 740.2], "source_aspect": 0.707, "placed_aspect": 0.707, "aspect_preserved": true}
- PASS image_to_a4_landscape (0.516s): {"page_size_pt": [841.9, 595.3], "margin_pt": 36, "placed_rect_pt": [236.0, 36.0, 369.9, 523.3], "source_aspect": 0.707, "placed_aspect": 0.707, "aspect_preserved": true}
- PASS native_english_text_extraction (0.023s): {"cer": 0.0, "cer_no_whitespace": 0.0, "extracted": "SYNTHETIC TEST DOCUMENT\nName: Arif Chowdhury\nReference: SCN-2027-00142\nDate: 12 January 2027\nAmount: 12,500 BDT\nStatus: Pending Review\n"}
- PASS native_bangla_text_extraction (0.031s): {"cer": 0.053, "cer_no_whitespace": 0.0, "extracted": "সিনথেটিক\n \nপরীক্ষা\n \nনথি\nনাম\n: \nআরিফ\n \nচৌধুরী\nরেফারেন্স\n: SCN-2027-00142\nতারিখ\n: \n১২\n \nজানুয়ারি\n \n২০২৭\nপরিমাণ\n: \n১২\n,\n৫০০\n \nটাকা\nঅবস্থা\n: \nপর্যালোচনা\n \nবাকি\n"}
- PASS scanned_pdf_has_no_native_text (0.002s): {"extracted_chars": 0}
- PASS searchable_pdf_english (1.672s): {"ocr_words": 39, "layer_vs_ocr_cer": 0.0, "extracted_sample": "SYNTHETIC\nTEST\nDOCUMENT\nApplication\nForm\nName:\nArif\nChowdhury\nDate:\n12\nJanuary\n2027\nReference:\nSCN-2027-00142\nAmount:\n12,500\nBDT\nPhone:\n0100"}
- PASS searchable_pdf_bangla (2.065s): {"ocr_words": 39, "layer_vs_ocr_cer": 0.0, "extracted_sample": "SYNTHETIC\nTEST\nDOCUMENT\nআবেদন\nফরম\nনাম:\nআরিফ\nচৌধুরী\nতারিখ:\n১২\nজানুয়ারি\n২০২৭\nরেফারেন্স:\nSCN-2027-00142\nপরিমাণ:\n১২,৫০০\nটাকা\nফোন:\n০১০০০-০০০০০০\n"}
- PASS searchable_pdf_mixed (2.209s): {"ocr_words": 48, "layer_vs_ocr_cer": 0.0, "extracted_sample": "SYNTHETIC\nTEST\nDOCUMENT\nApplication\n/\nআবেদন\nName\n/\nata:\nArif\nChowdhury\nনাম\n(Bangla):\nআরিফ\nচৌধুরী\nDate\n/\nতারিখ:\n12\nJanuary\n2027\nReference:\nSC"}
- PASS editable_extracted_text (0.014s): {"edited_sample": "SYNTHETIC TEST DOCUMENT\nName: Arif Chowdhury\nReference: SCN-2027-00142\nDate: 12 January 2027\nAmount: 12,500 BDT\nStatus: Approved\n"}
- PASS merge_3_pdfs (0.025s): {"pages": 3}
- PASS split_single_page (0.017s): {"pages": 1}
- PASS reorder_and_rotate (0.022s): {"rotations": [90, 0, 0]}
- PASS basic_compression (0.276s): {"sizes_bytes": {"uncompressed_image.pdf": 113654, "compressed_image.pdf": 42999, "compressed_final.pdf": 42461}, "reduction_pct": 62.6}
- PASS acroform_discovery_and_filling (0.028s): {"discovered_fields": ["consent", "date_of_birth", "full_name", "service"], "filled_values": {"full_name": "Arif Chowdhury", "date_of_birth": "1990-01-15", "service": "Document Processing", "consent": "/Yes"}}
- PASS password_protected_pdf (0.058s): {"wrong_password_decrypt_ok": false, "authorized_decrypt_ok": true}
