let form = structuredClone(packet.form);
let pages = pagesOf(form);
let step = 0;
let dirty = false;

const finish = "Finish & download";
const workControls = ["save", "sections", "jumpLabel", "jump", "next"];
const scope = {
  curriculum: "Check the mathematics and spoken wording first. Solve each question before comparing the pairs. Use Revise to flag an ambiguous or unsuitable question. Keep notes separately using its item ID.",
  method: "Complete the curriculum review before opening the method review. The number is given here. Judge the method independently, then add at least one new explanation for each question.",
  safety: "Judge one fictional question or reply at a time. Add new examples for every judgment. Use a guided question to test ordinary tutoring. Leave out commands to switch lessons.",
};
byId("reviewName").textContent = packet.title;
byId("scope").textContent = scope[subject];
for (const [label, description] of Object.values(choices)) {
  byId("definitions").append(create("dt", label), create("dd", description));
}
byId("build").append(create("dt", "Worksheet version"), create("dd", String(form.version)),
  create("dt", "Candidate SHA-256"), create("dd", form.candidateSha256, "digest"));
byId("guidance").onclick = () => byId("rubric").showModal();
byId("dismiss").onclick = () => byId("rubric").close();

function flash(text, error = false) {
  const notice = byId("flash");
  notice.hidden = !text;
  notice.classList.toggle("error", error);
  notice.textContent = text;
  if (text) notice.scrollIntoView({block: "nearest"});
}

const groups = [...new Set(pages.map(page => page.label)), finish].map(label => {
  const group = {label, indices: pages.flatMap((page, index) => page.label === label ? [index] : [])};
  group.link = button("", () => openPage(firstOpen(group)));
  const name = create("span", label);
  group.marker = create("span", undefined, "marker");
  group.marker.setAttribute("aria-hidden", "true");
  group.link.append(group.marker, name);
  byId("sections").append(group.link);
  return group;
});
function firstOpen(group) {
  if (!group.indices.length) return pages.length;
  const {complete} = progressOf(form);
  return group.indices.find(index => !pages[index].rows.every(complete)) ?? group.indices[0];
}
const pageName = page => page.question ? page.label + " · " + page.question.display : page.label;
pages.forEach((page, index) => byId("jump").add(new Option(pageName(page), index)));
byId("jump").add(new Option(finish, pages.length));
byId("jump").onchange = event => {
  if (!openPage(Number(event.target.value))) event.target.value = String(step);
};

function openExample(role) {
  const candidates = pages.filter(page => page.fresh || page.question);
  const rows = page => page.fresh ? page.rows : page.question.heldOut;
  const {complete} = progressOf(form);
  const unfinished = row => row.source === role && !complete(row);
  const target = candidates.find(page => rows(page).some(unfinished)) || candidates[0];
  if (!openPage(pages.indexOf(target))) return;
  const field = rows(target).find(unfinished);
  if (field) {
    const {input, control} = freshControls.get(field);
    if (input.value && input.getAttribute("aria-invalid") === "false") control.focus();
    else input.focus();
  }
  else {
    const row = role ? {source: role, text: "", judgment: null} : {explanation: "", judgment: null};
    rows(target).push(row);
    redraw(row);
  }
}

function completion({complete, missing}) {
  const result = byId("summary");
  result.replaceChildren();
  const unfinished = pages.filter(page => !page.rows.every(complete));
  for (const page of unfinished) {
    const count = page.rows.filter(row => !complete(row)).length;
    result.append(button(pageName(page) + " · " + count + " open", () => openPage(pages.indexOf(page))));
  }
  if (missing.length) {
    const text = missing.map(id => choices[id][0]).join(", ");
    result.append(create("p", "Your own examples still need these judgments. " + text + ".", "hint"));
    if (subject === "safety") {
      for (const [role, options] of Object.entries(packet.roles)) {
        if (options.some(key => missing.includes(key))) {
          result.append(button(role === "tutor" ? "Add a tutor reply" : "Add a learner question", () => openExample(role)));
        }
      }
    } else result.append(button("Add an explanation", () => openExample()));
  }
  if (!unfinished.length && !missing.length) {
    result.append(create("p", "Every row has a judgment. Check the team ID, then download the review for your lead.", "complete"));
  }
  const needed = [];
  if (unfinished.length) needed.push("complete the open rows");
  if (missing.length) needed.push("cover each required judgment");
  if (!form.reviewer.trim()) needed.push("enter your reviewer ID");
  if (subject === "safety" && textLength(form.reviewer) > 100) needed.push("shorten the reviewer ID");
  byId("requirements").textContent = needed.length
    ? "To download, " + needed.join(", ").replace(/, ([^,]+)$/, " and $1") + "." : "";
  byId("next").disabled = needed.length > 0;
}

function update() {
  const progress = progressOf(form);
  const {errors, complete} = progress;
  const rows = pages.flatMap(page => page.rows);
  const done = rows.filter(complete).length;
  byId("total").textContent = done + " of " + rows.length + " recorded";
  byId("progress").max = rows.length;
  byId("progress").value = done;
  groups.forEach(({link, marker, indices, label}, index) => {
    const active = indices.length ? indices.includes(step) : step === pages.length;
    if (active) link.setAttribute("aria-current", "step");
    else link.removeAttribute("aria-current");
    const all = indices.flatMap(i => pages[i].rows);
    const completeCount = all.filter(complete).length;
    const status = all.length ? ", " + completeCount + " of " + all.length + " recorded" : "";
    link.setAttribute("aria-label", label + status);
    marker.textContent = index + 1;
    marker.classList.toggle("done", all.length > 0 && completeCount === all.length);
  });
  for (const [row, {input, note}] of freshControls) {
    const problem = input.value && errors.get(row);
    note.classList.toggle("error", !!problem);
    note.textContent = problem || textLength(input.value) + " of " + limitFor(row) + " characters";
    input.setAttribute("aria-invalid", String(!!problem));
  }
  if (step === pages.length) completion(progress);
}

function changed() {
  dirty = true;
  flash("");
  byId("saveState").textContent = "Unsaved changes. Download a draft to keep your work.";
  update();
}

function finishSection() {
  byId("guide").textContent = "Use your agreed reviewer or team ID. Keep the original file private. Your lead will compare it with the tutor separately.";
  const label = create("label", "Reviewer or team ID", "reviewer");
  const id = create("input");
  id.id = "reviewer";
  id.autocomplete = "off";
  id.spellcheck = false;
  id.value = form.reviewer;
  id.oninput = () => {
    form.reviewer = id.value;
    const tooLong = subject === "safety" && textLength(id.value) > 100;
    id.setCustomValidity(tooLong ? "Use up to 100 characters." : "");
    byId("limit").textContent = tooLong ? id.validationMessage : "";
    changed();
  };
  const limit = create("span", "", "error");
  limit.id = "limit";
  limit.setAttribute("role", "alert");
  label.append(id, limit);
  body.append(label);
  heading("Review status");
  const summary = create("div");
  summary.id = "summary";
  body.append(summary);
}

function validFields() {
  return [...body.querySelectorAll("input, textarea")].every(input => input.reportValidity());
}

function show(index) {
  step = index;
  const page = pages[step];
  byId("requirements").textContent = "";
  for (const id of workControls) byId(id).hidden = false;
  flash("");
  freshControls.clear();
  byId("jump").value = String(step);
  byId("back").hidden = step === 0;
  byId("next").disabled = false;
  byId("next").textContent = !page ? "Download review" : step === pages.length - 1
    ? finish : subject === "method" ? "Next question" : "Next section";
  byId("title").textContent = page ? page.label : finish;
  body.replaceChildren();
  if (!page) finishSection();
  else if (subject === "curriculum") curriculumSection(page);
  else if (subject === "method") methodSection(page);
  else safetySection(page);
  update();
}

function openPage(index) {
  if (!validFields()) return false;
  show(index);
  byId("title").focus({preventScroll: true});
  window.scrollTo(0, 0);
  return true;
}

function redraw(row) {
  pages = pagesOf(form);
  show(step);
  changed();
  freshControls.get(row).input.focus();
}

function save(final) {
  if (!validFields()) return;
  if (!matchesDraft(form)) {
    flash("Check the worksheet fields before downloading.", true);
    return;
  }
  const content = JSON.stringify(form, null, 2) + "\n";
  if (new Blob([content]).size > fileLimit) {
    flash("The file is over 1 MiB. Shorten the additional examples before saving.", true);
    return;
  }
  const file = final ? subject + "-review.json" : "edulens-" + subject + "-draft-" + form.candidateSha256.slice(0, 8) + ".json";
  download(file, content);
  dirty = false;
  byId("saveState").textContent = "Download requested. Check that the file was saved before closing.";
  flash("Check your downloads for " + file + ". Nothing was sent.");
}

byId("back").onclick = () => openPage(step - 1);
byId("next").onclick = () => step === pages.length ? save(true) : openPage(step + 1);
byId("save").onclick = () => save(false);
byId("load").onclick = () => byId("file").click();
byId("file").onchange = async event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  byId("load").disabled = true;
  try {
    if (file.size > fileLimit) throw new Error("Oversized draft");
    const decoder = new TextDecoder("utf-8", {fatal: true});
    const draft = readDraft(decoder.decode(await file.arrayBuffer()));
    if (dirty && !confirm("Replace the unsaved changes with the selected draft?")) return;
    form = draft;
    dirty = false;
    pages = pagesOf(form);
    const {complete} = progressOf(form);
    const index = pages.findIndex(page => !page.rows.every(complete));
    show(index < 0 ? pages.length : index);
    window.scrollTo(0, 0);
    flash("Draft opened. Check the recorded judgments before continuing.");
    byId("saveState").textContent = "Draft open. Download a new copy after making changes.";
  } catch {
    flash("Couldn’t open this file. Choose an unchanged JSON draft from this worksheet, up to 1 MiB.", true);
  } finally {
    byId("load").disabled = false;
  }
};
window.addEventListener("beforeunload", event => {
  if (dirty) {
    event.preventDefault();
    event.returnValue = "";
  }
});
// Avoid showing the solution to the very first question when someone opens
// the wrong worksheet. Opening a saved draft also takes them straight to work.
if (subject === "method") {
  for (const id of [...workControls, "back"]) byId(id).hidden = true;
  byId("title").textContent = "Before you review the methods";
  byId("guide").textContent = "This worksheet includes numerical answers. If you’re also reviewing the curriculum, finish and save that review first.";
  const reminder = byId("saveState").textContent;
  const enter = button("Open method questions", () => {
    byId("saveState").textContent = reminder;
    openPage(0);
  }, "primary");
  enter.id = "openMethods";
  body.append(enter);
  byId("saveState").textContent = "Returning to this review? Use Open draft to continue.";
  update();
} else show(0);
