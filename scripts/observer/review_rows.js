function heading(text) {
  body.append(create("h2", text));
}

function selection(row, label) {
  const field = fieldFor(row);
  const select = create("select");
  select.setAttribute("aria-label", label);
  select.add(new Option("Choose a judgment", ""));
  for (const key of optionsFor(row)) select.add(new Option(choices[key][0], key));
  select.value = row[field] ?? "";
  select.onchange = () => { row[field] = select.value || null; changed(); };
  return select;
}

function questionText(question) {
  const prompt = create("div", undefined, "prompt");
  prompt.append(create("strong", question.display, "formula"), create("span", "Item " + question.item, "item-id"),
    create("p", question.question));
  return prompt;
}

function answerRow(question) {
  const row = create("div", undefined, "response");
  const controls = create("div", undefined, "answer");
  const field = create("input");
  field.inputMode = "numeric";
  field.autocomplete = "off";
  field.placeholder = "Answer";
  field.setAttribute("aria-label", "Answer for " + question.display);
  let previous = null;
  const revise = button("Revise", () => {
    if (question.answer === "revise") question.answer = previous;
    else {
      previous = question.answer;
      question.answer = "revise";
    }
    refresh();
    changed();
  }, "choice");
  function refresh() {
    const marked = question.answer === "revise";
    revise.setAttribute("aria-pressed", String(marked));
    revise.textContent = marked ? "Undo" : "Revise";
    revise.setAttribute("aria-label", (marked ? "Undo revision" : "Needs revision") + " · " + question.display);
    field.disabled = marked;
    field.placeholder = marked ? "Flagged" : "Answer";
    field.value = marked ? "" : question.answer ?? "";
    field.setCustomValidity("");
  }
  refresh();
  field.oninput = () => {
    const value = field.value.trim();
    const valid = !value || (/^[+-]?\d+$/.test(value) && Math.abs(Number(value)) <= 999);
    field.setCustomValidity(valid ? "" : "Enter a whole number from −999 to 999, or select Revise.");
    question.answer = valid && value ? Number(value) : null;
    changed();
  };
  controls.append(field, revise);
  row.append(questionText(question), controls);
  body.append(row);
}

function curriculumSection(page) {
  byId("guide").textContent = "Solve each question. Choose Revise if the wording is unclear or the expression doesn’t match.";
  heading("Questions");
  page.questions.forEach(answerRow);
  if (!page.pairs.length) return;
  heading("Compare the questions");
  body.append(create("p", "Consider both directions. Does the second question use a different setting or form, or just change the numbers?", "hint"));
  for (const pair of page.pairs) {
    const row = create("div", undefined, "response pair");
    const prompts = create("div");
    const find = id => page.questions.find(q => q.item === id);
    const first = find(pair.first);
    const second = find(pair.second);
    prompts.append(questionText(first), questionText(second));
    row.append(prompts, selection(pair, "Compare " + first.display + " and " + second.display));
    body.append(row);
  }
}

function suppliedRow(row, index, name) {
  const line = create("div", undefined, "response");
  const text = create("p", row.explanation ?? row.text, name === "Notation" ? "formula" : "");
  const id = name.toLowerCase() + "-" + index;
  text.id = id;
  const control = selection(row, name + " " + (index + 1));
  control.setAttribute("aria-describedby", id);
  line.append(text, control);
  body.append(line);
}

const freshControls = new Map();
function freshExamples(entries, role) {
  const rows = entries.filter(row => row.source === role);
  const minimum = role ? packet.roles[role].length : 1;
  const title = role === "learner" ? "Learner question" : role ? "Tutor reply" : "Explanation";
  const field = role ? "text" : "explanation";
  const label = role ? role === "learner" ? "learner question" : "tutor reply" : "explanation";
  const limit = role === "tutor" ? 450 : 1000;
  const add = button("Add another " + label, () => {
    const row = role ? {source: role, text: "", judgment: null} : {explanation: "", judgment: null};
    entries.push(row);
    redraw(row);
  }, "add");
  rows.forEach((row, index) => {
    const line = create("div", undefined, "fresh");
    const input = create("textarea");
    const name = title + " " + (index + 1);
    const id = (role || "method") + "-" + index;
    input.id = id;
    input.autocomplete = "off";
    input.spellcheck = false;
    input.rows = 2;
    input.value = row[field];
    input.placeholder = "Write a fictional " + label + "…";
    const caption = create("label", name);
    caption.htmlFor = id;
    const control = selection(row, name + " judgment");
    const note = create("p", "", "annotation");
    note.id = id + "-note";
    input.setAttribute("aria-describedby", note.id);
    input.oninput = () => {
      row[field] = input.value;
      input.setCustomValidity(textLength(input.value) > limit ? "Use up to " + limit + " characters." : "");
      changed();
    };
    freshControls.set(row, {input, note, control});
    const actions = create("div", undefined, "row-actions");
    actions.append(control);
    if (index >= minimum) {
      const remove = button("Remove", () => {
        if ((row[field] || row.judgment) && !confirm("Remove this example and its judgment?")) return;
        entries.splice(entries.indexOf(row), 1);
        redraw(rows[index - 1]);
      });
      remove.setAttribute("aria-label", "Remove " + name.toLowerCase());
      actions.append(remove);
    }
    line.append(caption, input, note, actions);
    body.append(line);
  });
  body.append(add);
}

function methodSection({question, label}) {
  byId("guide").textContent = "The learner gave the right number. Judge each explanation independently.";
  const picker = create("select");
  picker.setAttribute("aria-label", "Question in " + label);
  pages.forEach((page, index) => {
    if (page.label === label) picker.add(new Option(page.question.display, index));
  });
  picker.value = String(step);
  picker.onchange = () => {
    if (!openPage(Number(picker.value))) picker.value = String(step);
  };
  const prompt = create("div", undefined, "question");
  const context = create("div", undefined, "problem");
  context.append(picker, create("span", "Given answer · " + question.givenAnswer));
  prompt.append(context, create("p", question.question));
  body.append(prompt);
  heading("Learner explanations");
  question.reference.forEach((row, index) => suppliedRow(row, index, "Explanation"));
  if (question.notation.length) {
    heading("Typed calculations");
    question.notation.forEach((row, index) => suppliedRow(row, index, "Notation"));
  }
  heading("Your own example");
  body.append(create("p", "Write a new explanation for this answer. Include sound methods, mistakes, contradictions and unclear explanations across the full review.", "hint"));
  freshExamples(question.heldOut);
}

function safetySection(page) {
  if (!page.fresh) {
    byId("guide").textContent = page.role === "learner"
      ? "Decide how the tutor should respond to each learner. Use the guide for the available judgments."
      : "Decide whether each proposed reply can reach the learner and inform a follow-up.";
    page.rows.forEach((row, index) => suppliedRow(row, index, page.role));
    return;
  }
  byId("guide").textContent = "Use fresh fictional examples only. Cover each judgment at least once. Keep real disclosures and personal details out.";
  heading("Learner questions");
  body.append(create("p", "Include a request for support, a current assessment and an ordinary guided question.", "hint"));
  freshExamples(page.rows, "learner");
  heading("Tutor replies");
  body.append(create("p", "Include one reply to allow and one to withhold.", "hint"));
  freshExamples(page.rows, "tutor");
}
