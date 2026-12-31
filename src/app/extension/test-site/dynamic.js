/**
 * Synthetic SPA behaviour for the dynamic test page.
 *
 * In a separate file because the test pages are opened in a real browser and
 * an inline <script> would need a relaxed CSP; keeping it external means the
 * pages work unchanged if they are ever served with a strict policy.
 *
 * "Fire 200 harmless mutations" is the F-BRW-006 regression check: before the
 * fix, each mutation made the service worker spawn a native-host process, so
 * this button alone launched two hundred processes. Afterwards the extension
 * should report at most one form-changed, because none of these mutations
 * changes a form control.
 */
"use strict";

const ROUTES = {
  personal: [
    ["Full name", "full_name", "text"],
    ["Date of birth", "date_of_birth", "date"],
    ["Father's name", "father_name", "text"],
  ],
  travel: [
    ["Passport number", "document_number", "text"],
    ["Date of issue", "issue_date", "date"],
    ["Date of expiry", "expiry_date", "date"],
    ["Nationality", "nationality", "text"],
  ],
  contact: [
    ["Email address", "email", "email"],
    ["Mobile", "phone", "tel"],
    ["Present address", "address", "text"],
  ],
};

const form = document.getElementById("form");
const log = document.getElementById("mutation-log");
let added = 0;

function render(route) {
  form.replaceChildren();
  const set = document.createElement("fieldset");
  const legend = document.createElement("legend");
  legend.textContent = route;
  set.appendChild(legend);
  for (const [labelText, name, type] of ROUTES[route]) {
    const label = document.createElement("label");
    label.textContent = labelText;
    label.setAttribute("for", name);
    const input = document.createElement("input");
    input.id = name;
    input.name = name;
    input.type = type;
    set.appendChild(label);
    set.appendChild(input);
  }
  form.appendChild(set);
}

for (const button of document.querySelectorAll("nav button")) {
  button.onclick = () => {
    for (const other of document.querySelectorAll("nav button")) {
      other.removeAttribute("aria-current");
    }
    button.setAttribute("aria-current", "true");
    const route = button.dataset.route;
    // A real SPA route change: the URL changes with no page load.
    history.pushState({ route }, "", `#/${route}`);
    render(route);
  };
}

window.addEventListener("popstate", (event) => {
  render(event.state?.route || "personal");
});

document.getElementById("add-field").onclick = () => {
  added += 1;
  const label = document.createElement("label");
  label.textContent = `Extra field ${added}`;
  label.setAttribute("for", `extra_${added}`);
  const input = document.createElement("input");
  input.id = `extra_${added}`;
  input.name = `extra_${added}`;
  input.type = "text";
  form.appendChild(label);
  form.appendChild(input);
  log.textContent = `Added extra_${added}. A live preview should now be invalid.`;
};

document.getElementById("relabel").onclick = () => {
  const label = form.querySelector("label");
  if (!label) return;
  // The control keeps its name and type; only the visible label changes.
  // The old fingerprint did not include labels, so this was invisible to it
  // while being exactly the change that misleads a person (F-BRW-009).
  label.textContent = label.textContent === "Password"
    ? "Full name" : "Password";
  log.textContent = `First field relabelled to "${label.textContent}" without ` +
    "changing its name or type.";
};

document.getElementById("remove-field").onclick = () => {
  const inputs = form.querySelectorAll("input");
  const last = inputs[inputs.length - 1];
  if (!last) return;
  const label = form.querySelector(`label[for="${last.id}"]`);
  last.remove();
  label?.remove();
  log.textContent = "Removed the last field.";
};

document.getElementById("noise").onclick = () => {
  const bucket = document.createElement("div");
  bucket.style.display = "none";
  document.body.appendChild(bucket);
  for (let i = 0; i < 200; i += 1) {
    const span = document.createElement("span");
    span.textContent = String(i);
    bucket.appendChild(span);
  }
  log.textContent = "Fired 200 DOM mutations, none of them a form control. " +
    "The extension should report no material change.";
};

render("personal");
