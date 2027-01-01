# SCANER — Product Owner Manual Testing Guide

**Deliverable 09 · SCANER-REC-08 · branch `recovery/REC-08`**

This guide is written for you, not for a developer. It assumes no
programming knowledge. Everything you type is given in full; everything you
should see is described.

There are two parts.

* **Part A** is the things **only you can do** — the checks that need a
  person watching, which no script can perform. Six items. About ninety
  minutes.
* **Part B** is a walkthrough of the whole application, so you can see for
  yourself what it now does.

**Use only made-up documents.** Do not put your real NID, passport or any
real customer's papers into any test in this guide. Part B §9 explains how
to make a test document in thirty seconds.

---

## Before you start

### Start SCANER

Open **PowerShell** and type these four lines, one at a time. The first
moves to the project; the rest start the server.

```
cd d:\office\scaner\src\app\backend
$env:SCANER_DATA_DIR = "$env:LOCALAPPDATA\SCANER\data"
$env:SCANER_ALLOW_PLAINTEXT_SYNTHETIC = "1"
.venv\Scripts\uvicorn.exe scaner.main:app --app-dir src --host 127.0.0.1 --port 8765
```

The window will print some lines and then stay open. **Leave it open** —
that window *is* SCANER running. To stop it later, click in it and press
Ctrl+C.

If you have not built the interface since the last change, do this **once**
in a second PowerShell window first:

```
cd d:\office\scaner\src\app\frontend
npm run build
```

### Open it

Open Edge or Chrome and go to:

```
http://127.0.0.1:8765
```

Sign in with the account you already use. If this is a fresh data folder it
will ask you to create one.

---

# Part A — the six things only you can do

Each item says what to do, what to write down, and which finding it closes.

---

## A1. Watch the browser extension work in Edge

**Closes part of F-BRW-017.** Everything so far was driven by an automation
protocol. The finding asks for one journey watched by a person.

1. Open Edge. Go to `edge://extensions`.
2. Turn on **Developer mode** (switch, top left).
3. Click **Load unpacked** and choose:
   `d:\office\scaner\src\app\extension`
4. Write down the **ID** Edge shows for it.
5. Make sure SCANER is running (see above) and that you are signed in.
6. Open the synthetic test form. In a **third** PowerShell window:

   ```
   cd d:\office\scaner\src\app\extension\test-site
   d:\office\scaner\src\app\backend\.venv\Scripts\python.exe -m http.server 8099 --bind 127.0.0.1
   ```

   Leave that window open too, and in Edge go to
   `http://127.0.0.1:8099/index.html`.

   **Do not use a real visa portal or any real website.** This page is a
   made-up form that exists only for this test. (`ambiguous.html`,
   `multistep.html` and `dynamic.html` in the same folder are the harder
   cases, if you want to try them.)
7. Click the SCANER icon in the toolbar. The panel should open.
8. Choose the test person. Choose a document if it asks.
9. Click **Preview**. Look at the **From** column: every row should name a
   document, for example `Passport 2025 · passport_like · current`.
10. Click **Confirm**. The form fills.

**Write down:** Edge version (from `edge://version`), the extension ID, the
time, and whether every step behaved as described. A photograph of the
screen at step 9 is ideal.

**If anything differs**, write down exactly what you saw. A difference here
is more valuable than a success.

---

## A2. The same thing in Chrome

**Closes the rest of F-BRW-017.**

Identical to A1, with `chrome://extensions` and `chrome://version`.

---

## A3. The permission question

**This is the open question in F-BRW-018.** SCANER sometimes received a
browser permission without anybody granting it — in our tests, in both
browsers. We do not know why, and we cannot tell whether it happens in a
normal browser or only in the automated one.

**You are the only person who can answer this.**

While doing A1 and A2, watch for a permission prompt — a small box asking
whether SCANER may talk to its helper program on your computer.

Write down, for each browser:

* **Did a prompt appear?** Yes / No
* **If yes, did you click it?** Yes / No
* **Did the extension work anyway if you did not click it?** Yes / No

That is all. Three answers per browser. They will tell us more than twenty
more automated runs would.

---

## A4. The MFA decision

**This is a decision, not a test** — gate G4 in deliverable 08.

Two-step sign-in now works completely: you can turn it on from **Sign-in
security** in the left menu, and SCANER will ask for a code after your
password. Try it if you like — turn it on, sign out, sign back in, then
turn it off again.

**What is missing is not the feature. It is a rule.** Nothing in SCANER can
*require* anyone to turn it on. Someone who never turns it on signs in with
a password alone, for ever.

Choose one and write it down:

* **(a) Require it.** We add a setting — "every administrator must use
  two-step sign-in", or "everyone must" — with a grace period. About a
  day's work.
* **(b) Defer it, in writing.** The pilot runs with two-step sign-in
  optional, and we revisit it on a date you name. Reasonable while you are
  the only user; not reasonable if anyone else ever gets an account.

Please reply with (a) or (b) and, if (b), the date.

---

## A5. Read the Bangla

**Closes gate G14.** No Bengali speaker has read the Bangla in this
interface.

1. Click the **বাংলা** button at the top right.
2. Walk through every screen in the left menu.
3. Note anything that is wrong, unnatural, or where a conjunct renders
   badly.

The interface has 543 translated strings. Even twenty minutes of skimming
would be worth more than any check we can automate.

---

## A6. A quick keyboard and screen-reader pass

**Closes gate G15.**

**Keyboard:** from the sign-in screen, use only **Tab**, **Shift+Tab**,
**Enter** and **Space**. Can you reach everything? Can you always see where
you are? Note any control you cannot reach or cannot see focused.

**Screen reader:** press **Ctrl+Win+Enter** to start Narrator. Move through
a couple of screens. Note anything that is read as "button" with no name,
or any error message that is not announced. Press **Ctrl+Win+Enter** again
to stop it.

---

# Part B — see the whole application

Thirty minutes. Nothing here is required; it is so you can judge the work
yourself.

## 1. Dashboard

Every figure is read from the server. Click any card that looks like a
link — it should open the matching workspace. If something cannot be read,
the card says so instead of showing a zero.

## 2. Theme and language

Top right: **Dark / Light / System**, and **English / বাংলা**. Both
choices survive a reload. The ☰ button collapses the left menu to icons;
hovering still names each one.

## 3. Scan / Add document

Three ways in, all behaving the same: choose a file, drag one in, or
**paste an image from the clipboard** (the button, or Ctrl+V while you are
on this screen).

Notice what happens when you paste: **nothing is uploaded.** You see what
you are about to save — its name, its size, where it came from — and
nothing reaches SCANER until you click Import. SCANER never watches your
clipboard in the background; it reads it only when you ask.

## 4. Extract / Copy text (OCR)

Choose a document and run OCR. The page is on the left, the results on the
right.

* Click a word on the left — it is boxed on the image.
* Click **Show on document** beside an extracted value — it finds it, or
  says honestly that it could not.
* Every extracted value is labelled **OCR candidate**. Nothing is
  "verified" until a person says so, and when you verify one, it says who.

If the confidence is low, the screen tells you and says what to do about
it — straighten the page, crop it, improve the light — instead of quietly
presenting a bad reading as a result.

## 5. PDF & image tools

Open a PDF. **Every page renders**, not just the first. Thumbnails down the
side double as the page selector. Zoom in and out, reorder pages by
dragging **or with the ↑ and ↓ keys**, draw a redaction box on the page.

The result of an operation is labelled a **temporary output** until you
save it, and saving creates a **new document beside the original**. The
original is never altered.

## 6. Documents

List or grid. Search, filter by type and by where it is stored. Expiry
badges. **Version history** per document, so you can see what the earlier
versions were.

## 7. Profiles

If a person holds two passports, you can see which is **current** and which
is **superseded**, with the expiry of each, and every document-scoped value
names the document it came from.

## 8. Templates

Write a template with `{{full_name}}` in it, save it, choose a person, and
click **Preview**. Then click **Generate document** — and notice that
Generate only becomes available after a clean preview.

Now add a placeholder for something nobody has verified. The preview
refuses and **names the field**. That is the same rule the browser autofill
uses; there is only one copy of it.

## 9. Making a test document

Open Notepad, type a few lines of capital letters, and print it to PDF
(Ctrl+P → "Microsoft Print to PDF"). That is a perfectly good test
document. Please use something like this rather than a real identity paper.

## 10. Jobs

Filters, paging, and **Cancel** and **Retry** on the rows where they apply.
A cancelled job keeps whatever it finished — pages already scanned are
never thrown away.

## 11. Sign-in security

Described in A4.

## 12. Settings

Each setting says **where the server enforces it**, and that line is read
from the server rather than written into the page — so it cannot keep
claiming to take effect after it stops doing so. Type something out of
range and it tells you the range.

## 13. Audit

Everything you just did is in here, with filters and paging.

---

# What to send back

1. A1 / A2: browser versions, extension IDs, and whether each journey
   worked.
2. A3: three answers per browser.
3. A4: (a) or (b), with a date if (b).
4. A5: any Bangla that is wrong.
5. A6: anything unreachable by keyboard or unnamed to Narrator.
6. Anything in Part B that surprised you.

Items 1–3 are what close F-BRW-017 and answer F-BRW-018. Item 4 is a gate
that cannot be closed by anyone else.
