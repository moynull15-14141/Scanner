# SCANER — Device Testing Checklist for the Product Owner

This is the list of things that could not be tested on the development
machine, because it has no scanner attached and no phone to pair with. Each
one needs a person, a device and a few minutes. None of it needs any
programming.

Write down what happens. "It worked" is useful. "It worked but took 40
seconds" is more useful. "It showed a message I did not understand" is the
most useful of all — copy the message exactly.

---

## Before you start

You need:

* The computer SCANER is installed on.
* **A scanner**, plugged in and switched on, with its maker's driver
  installed. Note its brand and model — that goes in your notes.
* **A phone** with a camera and a normal web browser. Note its brand, model
  and which browser.
* **Paper you do not mind scanning.** Print a page of nonsense, or use a
  blank sheet with some handwriting on it. *Do not use a real passport, a
  real ID card, or any real customer's document.* Nothing in this checklist
  requires a real document and several things forbid it.

Start SCANER as you normally would and sign in. Go to the **Devices** tab.

---

## Part A — The scanner

### A1. Does the scanner appear?

Press **Re-check devices**.

* ☐ The scanner appears in the list, with a name you recognise.
* ☐ Write down exactly how the name appears.

**If it does not appear:** look for a line mentioning *Windows Image
Acquisition*. On the development machine that service was switched off and
SCANER said so instead of showing an error. If you see a message like that,
copy it down — that is the message working correctly, and the next step is
to start that Windows service.

### A2. Can you choose it?

* ☐ Select the scanner from the list.
* ☐ The settings below it change to match what the scanner can do.
* ☐ Write down which resolutions, colour modes and paper sizes it offers.

**This is the one that matters most.** Until this batch, choosing a
discovered scanner failed every time — SCANER listed it and then could not
select it. If this step works, the main repair of this batch is confirmed.

### A3. Scan one page

* ☐ Put your test page on the glass.
* ☐ Choose 300 dpi, colour, A4, flatbed.
* ☐ Press **Start acquisition**.
* ☐ A progress indicator appears while it works.
* ☐ When it finishes, a page appears that you can look at.
* ☐ **Is it actually in colour?** Look at it. If it is black and white
      speckles instead of colour, write that down immediately — that was a
      real fault that was fixed, and this is the check that proves the fix.

### A4. Do the settings you chose get used?

After the scan, SCANER shows **what you asked for** and **what the scanner
actually did**, side by side.

* ☐ Write down both.
* ☐ If they differ, write down exactly how. *A difference is not
      necessarily a fault* — many scanners quietly round a resolution.
      Knowing that they differ is the point.

### A5. Ask for something the scanner cannot do

* ☐ Try to choose a resolution or paper size your scanner does not offer.
* ☐ SCANER should refuse, and the message should name the setting.
* ☐ It should **not** quietly scan at a different setting instead.

### A6. Several pages at once

Only if your scanner has a document feeder (the tray on top).

* ☐ Put three pages in the feeder, choose **ADF**, ask for 3 pages.
* ☐ All three arrive, **in the right order**.
* ☐ Check page 2 really is page 2.

### A7. Stop one half-way

* ☐ Start a long scan (five pages or more, in the feeder).
* ☐ Press **Cancel** while it is still working.
* ☐ It stops.
* ☐ **The pages it had already scanned are still there.** They should not
      all vanish.
* ☐ It should say the result was partial, not pretend it finished.

### A8. Unplug it mid-scan

A deliberately unkind test. Skip it if you would rather not.

* ☐ Start a scan, then pull the scanner's cable out.
* ☐ SCANER shows a message naming the problem.
* ☐ SCANER does **not** freeze, and does not show a page of technical
      nonsense.
* ☐ Copy the message down.

### A9. Two scanners

Only if you can attach a second one.

* ☐ Both appear, with different names.
* ☐ Choose the **second** one and scan.
* ☐ **The page comes from the one you chose.** Check which machine's light
      came on.

This is the other half of the main repair. The old version always used the
first scanner no matter which one you picked.

### A10. The scanned page behaves like any other document

* ☐ Open the scanned page in Smart Scan Studio.
* ☐ Run OCR on it.
* ☐ **It is still marked unverified.** Scanning something does not verify
      anyone's identity, and nothing from it should be offered for autofill
      until a person has verified it through the normal review.
* ☐ Check no customer profile changed because you scanned a page.

---

## Part B — The phone

### B0. First, a decision only you can make

Mobile capture needs your phone to reach the computer over your network. On
the development machine this was blocked: Windows classified the network as
**Public** and adding a firewall rule needs administrator rights, which this
work was not authorised to use.

You need to choose one of:

* **(a)** Allow an inbound firewall rule for SCANER's capture port
  (8443 by default) on a private network only; **or**
* **(b)** Use a separate, isolated network — a guest Wi-Fi, or a phone
  hotspot both devices join — for testing.

☐ Write down which you chose. Option (b) is the safer one.

*Do not* open a port to the internet, set up a tunnel, or change your
router. None of that is authorised and none of it is needed.

### B1. Switch capture on

* ☐ Devices tab → Mobile capture → choose an address → **Enable**.
* ☐ A countdown appears showing how long it will stay on.
* ☐ Write down the address it offers.

### B2. The QR code

* ☐ Press **Create pairing code**.
* ☐ **A real square QR code appears** — not a line of text, not a link.
* ☐ Point your phone's camera at it. The phone offers to open a page.

If your phone camera reads it on the first try, write that down; if you had
to move closer or try twice, write that down too. About one code in fifty
used to be unreadable and that was fixed, so this is worth recording.

### B3. The certificate warning

* ☐ When the page opens, note whether the phone warns about the
      certificate.
* ☐ If it does, **do not click through it yet.** First download the CA
      certificate from the Devices tab and install it on the phone, then try
      again.

You should never have to ignore a security warning to use this. If the only
way to get in is to ignore one, that is a fault — write it down.

### B4. The phone asks; you approve

* ☐ The phone says it is waiting for approval.
* ☐ **On the computer**, a new device appears asking to pair, with a label
      like "Android phone (Chrome)".
* ☐ The phone cannot get in until you press **Approve** on the computer.
* ☐ Try waiting a minute before approving, and check the phone is still
      waiting rather than having let itself in.

### B5. Take some pictures

*Use your nonsense test page, not a real document.*

* ☐ Take three photographs with the phone.
* ☐ All three appear as separate pages you can see.
* ☐ Choose several photographs at once from the gallery — **check that all
      of them arrive, not just the first one.**

### B6. Change your mind

* ☐ **Retake** page 2. The new picture replaces it.
* ☐ **Rotate** a page. It turns.
* ☐ **Reorder** the pages. They move.
* ☐ **Delete** one. It goes.
* ☐ None of this has sent anything to the computer yet.

### B7. Send them

* ☐ Press the send button.
* ☐ A progress indicator appears.
* ☐ It says the pages went to the desktop review queue, and that nothing is
      verified yet.

### B8. Interrupt it

* ☐ Start a transfer, then turn the phone's Wi-Fi off half-way.
* ☐ Turn it back on.
* ☐ It either resumes or tells you clearly that it failed. It should not sit
      there silently forever.

### B9. Review on the computer

* ☐ The transfer appears in **Incoming transfers**.
* ☐ It shows which device sent it, when, and how many pages.
* ☐ **The pages are in the order you left them in.**
* ☐ It says clearly that nothing is verified.
* ☐ Press **Accept**.
* ☐ The pages appear in the documents list.
* ☐ **They are still unverified** and not attached to any customer.

### B10. Let it expire

* ☐ Create a pairing code and do not use it. After ten minutes the phone
      should be refused.
* ☐ Leave capture switched on and do not touch it. When the countdown
      reaches zero, capture should switch itself off.

### B11. Revoke

* ☐ With the phone paired and working, press **Revoke** on the computer.
* ☐ Try to send another page from the phone. **It must be refused.**
* ☐ Try pressing **Approve** on that same device again. It should refuse —
      a revoked device must stay revoked.

This was a real fault: revoking and then approving used to bring the device
back to life. This is the check that proves the fix.

### B12. An uninvited phone

* ☐ With capture switched on but with no pairing code created, try to open
      the capture address on a phone.
* ☐ It should get nowhere.

---

## Part C — Housekeeping

* ☐ Switch mobile capture **off** when you have finished testing.
* ☐ Check that the paired device disappears from the list.
* ☐ If you chose option (a) in B0, remove the firewall rule you added.
* ☐ Delete the test documents you created.

---

## What to send back

1. The scanner's brand and model, and whether A1 to A10 passed.
2. The phone's brand, model and browser, and whether B1 to B12 passed.
3. Which option you chose in B0.
4. **Every message you did not understand, copied exactly.**
5. Anything that took surprisingly long.
6. Anything that worked but felt wrong.

Point 6 matters more than it sounds. Most of what was fixed in this batch
was technically working and behaving wrongly.

---

## What is already known and does not need testing

You do not need to check these — they were verified on the development
machine and have evidence behind them:

* Oversized, corrupt or wrongly-typed files are refused.
* The pairing code cannot be used to send pages; only an approved device can.
* The phone cannot approve itself.
* Turning capture off revokes every paired device.
* An accepted capture is never automatically verified or attached to anyone.
* Scanned pages are stored exactly as they arrived and cannot be altered.
* Discovery does not crash when no scanner is present.

If any of those turns out to be false on your machine, that is important and
worth reporting immediately.
