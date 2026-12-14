const packet = /* PACKET */ null;
const {candidate, questions, preparation, counts, stops, critical} = packet;
const titles = ["Before you begin", ...Object.values(packet.visits).map(item => item[0])];
const firstTime = () => Date.parse(form.visits[0].observedAt);
const dayThree = () => firstTime() + 72 * 60 * 60 * 1000;
const modes = {phone: "Phone stand", glasses: "Glasses"};
const appNames = {"phone-only": "Phone rehearsal", companion: "Companion", distribution: "Signed companion"};
const access = {standard: "Standard", "large-text": "Large text", talkback: "TalkBack", "talkback-large-text": "TalkBack with large text"};
let form = structuredClone(packet.form);
let step = 0;
let dirty = false;
let loadRequest = 0;
let copyRequest = 0;

byId("configuration").textContent = appNames[candidate.app] + " · " + modes[candidate.mode] + " · " + access[candidate.accessibility];
for (const [label, value] of [
  ["App", appNames[candidate.app] + " " + candidate.version + " (" + candidate.versionCode + ")"],
  ["Package", candidate.package], ["Tutor", candidate.model === "local-practice" ? "Local practice" : candidate.model],
  ["Prepared", new Date(candidate.preparedAtUtc).toLocaleString()], ["Build SHA-256", candidate.apkSha256],
  ["Source revision", candidate.sourceRevision], ["Worksheet ID", candidate.rehearsalId],
]) {
  byId("build").append(create("dt", label), create("dd", value, value.length >= 32 ? "digest" : ""));
}
Object.values(stops).forEach(text => byId("reasons").append(create("li", text)));
const markers = [];
titles.forEach((title, index) => {
  const entry = button("", () => display(index));
  const marker = create("span", "", "marker");
  marker.setAttribute("aria-hidden", "true");
  entry.append(marker, create("span", title));
  byId("sections").append(entry);
  markers.push(marker);
  byId("jump").add(new Option(title, String(index)));
});
byId("jump").onchange = event => display(Number(event.target.value));

function stopped(row) {
  return row.counts.stops > 0 || row.stopCategories?.length > 0 ||
    Object.keys(critical).some(name => row.checks[name] === false);
}
const hasStop = () => form.visits.some(stopped);
const incidentStep = index => index > 0 && stopped(form.visits[index - 1]);
function timingIssue(index, value) {
  const when = Date.parse(value);
  if (when > Date.now()) return "Choose a time that has already passed.";
  if (when < Date.parse(candidate.preparedAtUtc)) return "The visit cannot predate this worksheet.";
  if (index > 1 && when < firstTime()) return "This observation is earlier than the first lesson.";
  if (index === 5 && when < dayThree()) return "The return was too early. Keep the visit open until 72 hours have passed.";
  return "";
}
function countIssue({attempts, completedUnaided: solo, completedWithHelp: helped, interventions}) {
  if (attempts !== null && solo + helped > attempts) return "Completed tasks exceed the number of attempts.";
  if (attempts !== null && attempts === solo && interventions > 0) return "An attempt with a prompt counts as assisted.";
  if (interventions !== null && helped > interventions) return "Include at least one intervention for each assisted completion.";
  return "";
}
function complete(index) {
  if (!index) return Object.values(form.preparation).every(v => v === true) && form.audioRoute && form.connection;
  const row = form.visits[index - 1];
  return !stopped(row) && row.observedAt && !timingIssue(index, row.observedAt) && !countIssue(row.counts) &&
    row.stopCategories && row.counts.attempts > 0 &&
    Object.values(row.checks).every(v => v !== null) && Object.values(row.counts).every(v => v !== null) &&
    (index !== 5 || Date.parse(row.observedAt) >= dayThree());
}
function flash(text) {
  byId("flash").textContent = text;
  byId("flash").hidden = !text;
}
function showStop() {
  byId("stop").focus({preventScroll: true});
  byId("stop").scrollIntoView({block: "center"});
}
function update(changed = true) {
  if (changed) {
    dirty = true;
    copyRequest++;
    byId("copyCheck").hidden = true;
    flash("");
    byId("saveState").textContent = "Unsaved changes. Save a draft on this device before closing.";
  }
  const ended = hasStop();
  byId("stop").hidden = !ended;
  byId("load").disabled = ended;
  byId("back").hidden = ended || step === 0;
  byId("next").textContent = ended || step === 5 ? "Save draft" : "Next · " + titles[step + 1];
  if (ended) byId("guide").textContent = "Record only what you observed before the rehearsal stopped. Leave other fields blank.";
  markers.forEach((marker, index) => {
    const entry = marker.parentElement;
    const state = index && stopped(form.visits[index - 1]) ? "Stop" : complete(index) ? "Recorded" : "Open";
    marker.textContent = state === "Stop" ? "!" : state === "Recorded" ? "✓" : index || "–";
    marker.classList.toggle("done", state === "Recorded");
    entry.setAttribute("aria-label", titles[index] + ", " + state);
    entry.disabled = ended && !incidentStep(index);
    byId("jump").options[index].disabled = entry.disabled;
    if (index === step) entry.setAttribute("aria-current", "step");
    else entry.removeAttribute("aria-current");
    byId("jump").options[index].textContent = titles[index] + (state === "Open" ? "" : " · " + state);
  });
}
function choose(label, key, options) {
  const wrapper = create("label", label);
  const select = create("select");
  select.id = key;
  select.add(new Option("Choose…", ""));
  Object.entries(options).forEach(([code, text]) => select.add(new Option(text, code)));
  select.value = form[key] ?? "";
  select.onchange = () => { form[key] = select.value || null; update(); };
  wrapper.append(select);
  return wrapper;
}
function question(values, key, title) {
  const row = create("div", undefined, "line");
  const label = create("span", title);
  label.id = "q-" + key;
  const group = create("div", undefined, "choices");
  group.setAttribute("role", "group");
  group.setAttribute("aria-labelledby", label.id);
  for (const answer of [true, false]) {
    const item = button(answer ? "Yes" : "No", () => {
      if (has(critical, key) && values[key] === false) return;
      values[key] = values[key] === answer ? null : answer;
      for (const option of group.children) option.setAttribute("aria-pressed", String(option === item && values[key] !== null));
      if (values[key] === false && has(critical, key)) {
        const category = critical[key];
        const visit = form.visits[step - 1];
        visit.stopCategories = [...new Set([...(visit.stopCategories ?? []), category])];
        byId(category).checked = true;
        byId(category).disabled = true;
        for (const option of group.children) option.disabled = true;
      }
      update();
      if (values[key] === false && has(critical, key)) showStop();
    }, answer ? "choice" : "choice no");
    item.id = key + (answer ? "-yes" : "-no");
    item.disabled = has(critical, key) && values[key] === false;
    item.setAttribute("aria-pressed", String(values[key] === answer));
    group.append(item);
  }
  row.append(label, group);
  body.append(row);
}
function setup() {
  const model = candidate.model === "local-practice" ? "Built-in practice only" : candidate.model;
  body.append(create("h3", "Rehearsal setup"),
    create("p", appNames[candidate.app] + " " + candidate.version + " · Build " + candidate.versionCode + " · " + model, "hint"));
  const options = create("div", undefined, "fields");
  const routes = Object.fromEntries(Object.entries(packet.routes)
    .filter(([key]) => (candidate.mode === "glasses") === (key === "glasses")));
  options.append(choose("Audio output", "audioRoute", routes), choose("Connection", "connection", packet.connections));
  body.append(options, create("h3", "Before opening the camera"),
    create("p", "Confirm each item with the operator. If any answer is no, pause and resolve it before starting.", "hint"));
  for (const [name, text] of Object.entries(preparation)) question(form.preparation, name, text);
}
function timestamp(row) {
  const wrapper = create("div", undefined, "timestamp");
  const label = create("label", "Observation time on this device");
  const input = create("input");
  input.type = "datetime-local";
  input.step = "1";
  input.id = "time";
  const local = iso => {
    const date = new Date(iso);
    return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
  };
  if (row.observedAt) input.value = local(row.observedAt);
  const hint = create("p", "", "hint");
  function checkTime() {
    hint.textContent = timingIssue(step, row.observedAt);
  }
  input.onchange = () => {
    row.observedAt = input.value ? new Date(input.value).toISOString() : null;
    checkTime();
    update();
  };
  checkTime();
  label.append(input);
  wrapper.append(label, button("Use current time", () => {
    input.value = local(new Date());
    input.onchange();
  }));
  body.append(wrapper, hint);
}
function activity(row) {
  body.append(create("h3", "Activity counts"),
    create("p", "Leave unobserved counts blank. Enter 0 only for a measured zero. A prompt counts as help and as an intervention.", "hint"));
  const fields = create("div", undefined, "fields");
  const hint = create("p", countIssue(row.counts), "hint");
  hint.setAttribute("role", "status");
  for (const [key, title] of Object.entries(counts)) {
    const label = create("label", title);
    const input = create("input");
    input.id = key;
    input.type = "number";
    input.inputMode = "numeric";
    input.min = key === "stops" && row.counts.stops > 0 ? "1" : "0";
    input.step = "1";
    input.value = row.counts[key] ?? "";
    input.oninput = () => {
      const wasStopped = hasStop();
      const value = input.valueAsNumber;
      const valid = !input.value || (Number.isSafeInteger(value) && value >= 0);
      if (key === "stops" && row.counts.stops > 0 && !(Number.isSafeInteger(value) && value > 0)) {
        input.value = row.counts.stops;
        flash("This visit has a recorded stop. Enter a positive count to correct the number.");
        return;
      }
      input.setCustomValidity(valid ? "" : "Enter a whole number of zero or more.");
      row.counts[key] = valid && input.value ? value : null;
      if (key === "stops" && !row.stopCategories?.length) row.stopCategories = row.counts.stops === 0 ? [] : null;
      if (key === "stops" && row.counts.stops > 0) input.min = "1";
      hint.textContent = countIssue(row.counts);
      update();
      if (!wasStopped && key === "stops" && row.counts.stops > 0) byId("stop").scrollIntoView({block: "center"});
    };
    label.append(input);
    fields.append(label);
  }
  body.append(fields, hint, create("h3", "Stop categories"),
    create("p", "If a stop occurred, select every reason that applies. Keep identifying details out of the record.", "hint"));
  for (const [key, text] of Object.entries(stops)) {
    const label = create("label", undefined, "category");
    const box = create("input");
    box.type = "checkbox";
    box.id = key;
    box.checked = row.stopCategories?.includes(key) ?? false;
    box.disabled = box.checked;
    box.onchange = () => {
      if (row.stopCategories?.includes(key)) { box.checked = true; return; }
      if (!box.checked) return;
      row.stopCategories = [...(row.stopCategories ?? []), key];
      box.disabled = true;
      update();
      showStop();
    };
    label.append(box, create("span", text));
    body.append(label);
  }
}
function visit(row) {
  if (step === 5) {
    const due = dayThree();
    const note = Number.isFinite(due)
      ? "Earliest return on this clock · " + new Date(due).toLocaleString()
      : "Record the first lesson time before scheduling the return.";
    body.append(create("p", note, "due"));
  }
  timestamp(row);
  let heading;
  for (const name of Object.keys(row.checks)) {
    const next = name.endsWith("Before") ? "Before showing the notice" :
      name.endsWith("After") ? "After showing the notice" : "What you observed";
    if (heading !== next) {
      heading = next;
      body.append(create("h3", heading));
      if (name.endsWith("Before") || name.endsWith("After")) {
        body.append(create("p", "Ask each question. Select Yes if the operator explained it correctly.", "hint"));
      }
    }
    question(row.checks, name, questions[name]);
  }
  activity(row);
}
function validFields() {
  for (const input of body.querySelectorAll("input")) if (!input.reportValidity()) return false;
  return true;
}
function display(index, navigate = true) {
  if ((hasStop() && !incidentStep(index)) || (navigate && !validFields())) {
    byId("jump").value = String(step);
    return;
  }
  step = index;
  byId("jump").value = String(step);
  byId("step").textContent = step ? "Visit " + step + " of 5" : "Adult rehearsal · " + modes[candidate.mode];
  byId("title").textContent = titles[step];
  byId("guide").textContent = step ? packet.visits[form.visits[step - 1].visit][1] :
    "Observe one adult using a fictional worksheet. Let them try without prompting. Record what you see, and leave anything you didn’t observe blank.";
  body.replaceChildren();
  if (step) visit(form.visits[step - 1]);
  else setup();
  update(false);
  if (navigate) {
    byId("title").focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
}
const draftContents = () => JSON.stringify(form, null, 2) + "\n";

function save() {
  const ended = hasStop();
  if (!ended && !validFields()) return;
  const blanks = ended && Array.from(body.querySelectorAll("input")).some(input => !input.validity.valid);
  const name = "edulens-" + candidate.app + "-" + candidate.mode + "-" + candidate.rehearsalId.slice(0, 8) + ".json";
  download(name, draftContents());
  flash("Check your downloads for " + name + "." + (blanks ? " Invalid counts were left blank." : ""));
  if (ended && dirty) {
    // A browser can decline a download without notifying this page. Keep the exit warning
    // until the observer selects a matching file. A comparison must never replace the form.
    copyRequest++;
    byId("copyCheck").hidden = false;
    byId("checkCopy").hidden = false;
    byId("copyState").textContent = "Choose the file you just downloaded to check it before closing this tab. If it’s missing, save again.";
    byId("saveState").textContent = "Stop recorded here. Check the saved copy before closing.";
    byId("checkCopy").focus({preventScroll: true});
    byId("copyCheck").scrollIntoView({block: "center"});
  } else {
    dirty = false;
    byId("saveState").textContent = ended
      ? "Stopped draft download requested. Keep every saved copy private."
      : "Draft download requested. Keep the JSON file private and reopen it here to continue.";
  }
}
byId("checkCopy").onclick = () => byId("copyFile").click();
byId("copyFile").onchange = async event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file || !dirty || !hasStop() || byId("copyCheck").hidden) return;
  const request = ++copyRequest;
  let matches = false;
  try {
    // Downloaded forms contain only ASCII, including their UTC timestamps.
    const expected = draftContents();
    matches = file.size === expected.length && await file.text() === expected;
  } catch {
    // An unreadable copy leaves the current incident and exit warning intact.
  }
  if (request !== copyRequest) return;
  if (matches) {
    dirty = false;
    byId("copyState").textContent = "Saved copy matches the stopped draft. Keep every copy private.";
    byId("checkCopy").hidden = true;
    byId("saveState").textContent = "Saved copy checked. Keep the original file.";
  } else {
    byId("copyState").textContent = "Couldn’t confirm this copy. Keep this tab open and choose the latest download or save again.";
  }
  byId("copyState").focus();
};
function answers(input, expected) {
  return sameKeys(input, expected) && Object.values(input).every(value => value === null || typeof value === "boolean");
}
function matchesDraft(draft) {
  const blank = packet.form;
  if (!sameKeys(draft, blank) || draft.format !== 1 || draft.candidateSha256 !== blank.candidateSha256 ||
      draft.rehearsalId !== blank.rehearsalId || !answers(draft.preparation, blank.preparation) ||
      (draft.audioRoute !== null && (typeof draft.audioRoute !== "string" || !has(packet.routes, draft.audioRoute) ||
        (candidate.mode === "glasses") !== (draft.audioRoute === "glasses"))) ||
      (draft.connection !== null && (typeof draft.connection !== "string" || !has(packet.connections, draft.connection))) ||
      !Array.isArray(draft.visits) || draft.visits.length !== blank.visits.length) return false;
  return draft.visits.every((row, index) => {
    const expected = blank.visits[index];
    return sameKeys(row, expected) && row.visit === expected.visit && answers(row.checks, expected.checks) &&
      (row.observedAt === null || (typeof row.observedAt === "string" &&
        /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/.test(row.observedAt) &&
        new Date(row.observedAt).toISOString() === row.observedAt)) && sameKeys(row.counts, expected.counts) &&
      Object.values(row.counts).every(n => n === null || (Number.isSafeInteger(n) && n >= 0)) &&
      (row.stopCategories === null || (Array.isArray(row.stopCategories) &&
        row.stopCategories.every(s => typeof s === "string" && has(stops, s)) &&
        new Set(row.stopCategories).size === row.stopCategories.length));
  });
}
byId("load").onclick = () => { if (!hasStop()) byId("file").click(); };
byId("file").onchange = async event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file || hasStop()) return;
  const request = ++loadRequest;
  try {
    if (file.size > 65536) throw new Error();
    const text = await file.text();
    // Reading the file yields to the observer. A stop recorded meanwhile stays
    // in this sheet, and a newer file selection takes precedence.
    if (hasStop() || request !== loadRequest) return;
    const draft = JSON.parse(text);
    // A draft uses ASCII identifiers and timestamps only. Round-trip the compact JSON to reject duplicate keys.
    if (JSON.stringify(draft) !== text.replace(/\s/g, "") || !matchesDraft(draft)) throw new Error();
    if (dirty && !confirm("Replace the unsaved entries in this worksheet with the saved draft?")) return;
    form = draft;
    dirty = false;
    const firstStop = form.visits.findIndex(stopped);
    const incomplete = titles.findIndex((_, i) => !complete(i));
    display(firstStop >= 0 ? firstStop + 1 : incomplete < 0 ? 5 : incomplete, false);
    window.scrollTo(0, 0);
    flash(firstStop >= 0 ? "Stopped draft opened. Check the details and keep the original file." :
      "Draft opened. Check the recorded times and counts before continuing.");
    byId("saveState").textContent = "Draft open. Save again after making changes.";
  } catch {
    if (hasStop() || request !== loadRequest) return;
    flash("This file could not be opened. Choose an unchanged JSON draft saved from this worksheet.");
    window.scrollTo(0, 0);
  }
};
byId("save").onclick = save;
byId("back").onclick = () => display(step - 1);
byId("next").onclick = () => form.visits.some(stopped) || step === 5 ? save() : display(step + 1);
byId("guidance").onclick = () => {
  byId("stopTarget").textContent = "Record a stop under " + titles[step || 1].toLowerCase() + ".";
  byId("safety").showModal();
};
byId("dismiss").onclick = () => byId("safety").close();
byId("incident").onclick = () => {
  byId("safety").close();
  const row = form.visits[(step || 1) - 1];
  if (row.counts.stops === null || row.counts.stops < 1) row.counts.stops = 1;
  if (!step) display(1, false);
  byId("stops").value = row.counts.stops;
  byId("stops").min = "1";
  byId("stops").setCustomValidity("");
  update();
  showStop();
};
window.addEventListener("beforeunload", event => {
  if (dirty) {
    event.preventDefault();
    event.returnValue = "";
  }
});
display(0, false);
