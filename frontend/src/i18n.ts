export type Lang = "en" | "bn";

export const STRINGS = {
  en: {
    appName: "SCANER", tagline: "Scan once. Verify once. Reuse with control.",
    quickTools: "Quick Tools", workspace: "Professional Workspace",
    dashboard: "Dashboard", scanAdd: "Scan / Add document", extractCopy: "Extract / Copy text",
    pdfTools: "PDF & Image tools", profilesCases: "Profiles & Cases",
    fillForm: "Fill form", jobs: "Jobs", audit: "Audit", settings: "Settings",
    planned: "Planned", foundation: "Core foundation (PH-04.01)",
    demoJob: "Run demonstration job", jobProgress: "Job progress",
    systemInfo: "System information", encryption: "Database encryption",
    login: "Log in", logout: "Log out", lock: "Lock", unlock: "Unlock",
    username: "Username", password: "Password", displayName: "Display name",
    workspaceName: "Workspace name", setupTitle: "First-run administrator setup",
    setupButton: "Create administrator", loginTitle: "Log in to SCANER",
    syntheticWarning: "Synthetic development mode: database is not encrypted. Production requires SQLCipher key; plaintext fallback is unavailable.",
    encryptedMode: "Database encrypted with SQLCipher.",
    role: "Role", welcome: "Welcome", notImplemented: "Not implemented in PH-04.01",
    language: "বাংলা",
  },
  bn: {
    appName: "SCANER", tagline: "একবার স্ক্যান। একবার যাচাই। নিয়ন্ত্রিত পুনঃব্যবহার।",
    quickTools: "দ্রুত টুলস", workspace: "পেশাদার ওয়ার্কস্পেস",
    dashboard: "ড্যাশবোর্ড", scanAdd: "স্ক্যান / নথি যোগ করুন", extractCopy: "টেক্সট বের করুন / কপি করুন",
    pdfTools: "PDF ও ছবির টুলস", profilesCases: "প্রোফাইল ও কেস",
    fillForm: "ফর্ম পূরণ করুন", jobs: "জবসমূহ", audit: "অডিট", settings: "সেটিংস",
    planned: "পরিকল্পিত", foundation: "মূল ভিত্তি (PH-04.01)",
    demoJob: "ডেমো জব চালান", jobProgress: "জবের অগ্রগতি",
    systemInfo: "সিস্টেম তথ্য", encryption: "ডেটাবেস এনক্রিপশন",
    login: "লগ ইন", logout: "লগ আউট", lock: "লক করুন", unlock: "আনলক করুন",
    username: "ব্যবহারকারীর নাম", password: "পাসওয়ার্ড", displayName: "প্রদর্শিত নাম",
    workspaceName: "ওয়ার্কস্পেসের নাম", setupTitle: "প্রথমবার প্রশাসক সেটআপ",
    setupButton: "প্রশাসক তৈরি করুন", loginTitle: "SCANER-এ লগ ইন করুন",
    syntheticWarning: "সিনথেটিক ডেভেলপমেন্ট মোড: ডেটাবেস এনক্রিপ্ট করা নয়। প্রোডাকশনে SQLCipher কী আবশ্যক; প্লেইনটেক্সট ফলব্যাক নেই।",
    encryptedMode: "SQLCipher দিয়ে ডেটাবেস এনক্রিপ্ট করা।",
    role: "ভূমিকা", welcome: "স্বাগতম", notImplemented: "PH-04.01-এ বাস্তবায়িত নয়",
    language: "English",
  },
} as const;

export type Strings = (typeof STRINGS)["en"];
