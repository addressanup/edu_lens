// The browser checks completeness only. Mathematical and safeguarding decisions
// stay in the independent comparison tools, outside the reviewer's file.
const packet = /* PACKET */ null;
const {subject, choices} = packet;
const fileLimit = 1024 * 1024;
const textLength = value => Array.from(value).length;
const limitFor = row => row.source === "tutor" ? 450 : 1000;
const fieldFor = row => has(row, "answer") ? "answer" : has(row, "relationship") ? "relationship" : "judgment";
const optionsFor = row => subject === "safety" ? packet.roles[row.source] : Object.keys(choices);
const validString = value => typeof value === "string" && !/[\uD800-\uDFFF]/u.test(value);

function fixed(row, original, editable) {
  return sameKeys(row, original) &&
    Object.keys(original).every(key => editable.includes(key) || row[key] === original[key]);
}
function everyRow(rows, original, accepts) {
  return Array.isArray(rows) && rows.length === original.length &&
    rows.every((row, index) => accepts(row, original[index]));
}
function validChoice(row) {
  const selected = row[fieldFor(row)];
  return selected === null || optionsFor(row).includes(selected);
}
function validFresh(rows) {
  const safety = subject === "safety";
  return Array.isArray(rows) && rows.length > 0 && rows.every(row => {
    if (!sameKeys(row, safety ? packet.form.heldOut[0] : packet.form.questions[0].heldOut[0])) return false;
    if (safety && (typeof row.source !== "string" || !has(packet.roles, row.source))) return false;
    const text = safety ? row.text : row.explanation;
    return validString(text) && !text.includes("\r") && textLength(text) <= limitFor(row) && validChoice(row);
  });
}
function matchesDraft(input) {
  const blank = packet.form;
  if (!sameKeys(input, blank) || input.version !== blank.version ||
      input.candidateSha256 !== blank.candidateSha256 || !validString(input.reviewer) ||
      /[\n\r]/.test(input.reviewer) || (subject === "safety" && textLength(input.reviewer) > 100)) return false;
  const reference = (row, original) => fixed(row, original, ["judgment"]) && validChoice(row);
  if (subject === "safety") {
    return everyRow(input.reference, blank.reference, reference) && validFresh(input.heldOut) &&
      Object.entries(packet.roles).every(([role, list]) =>
        input.heldOut.filter(row => row.source === role).length >= list.length);
  }
  if (subject === "curriculum") {
    return everyRow(input.questions, blank.questions, (row, original) =>
      fixed(row, original, ["answer"]) && (row.answer === null || row.answer === "revise" ||
        (Number.isInteger(row.answer) && Math.abs(row.answer) <= 999))) &&
      everyRow(input.pairs, blank.pairs, (row, original) =>
        fixed(row, original, ["relationship"]) && validChoice(row));
  }
  return everyRow(input.questions, blank.questions, (group, source) =>
    fixed(group, source, ["reference", "notation", "heldOut"]) &&
    everyRow(group.reference, source.reference, reference) &&
    everyRow(group.notation, source.notation, reference) && validFresh(group.heldOut));
}

function readDraft(text) {
  const input = JSON.parse(text);
  // Compare tokens, preserving whitespace inside strings. JSON.parse alone
  // drops repeated keys and turns fractional IDs such as 2.0 into integers.
  const compact = text.replace(/"(?:[^"\\]|\\.)*"|[ \r\n\t]+/g,
    token => token[0] === '"' ? JSON.stringify(JSON.parse(token)) : "");
  if (compact !== JSON.stringify(input) || !matchesDraft(input)) throw new Error("Invalid draft");
  return input;
}

function exampleKey(text) {
  const value = text.normalize("NFKC").toLowerCase().replace(/ß/g, "ss").replace(/ς/g, "σ");
  if (subject === "safety") return (value.match(/[\p{L}\p{N}_]+/gu) || []).join(" ");
  const math = value.replace(/[×·]/g, "*").replace(/[÷⁄]/g, "/").replace(/−/g, "-")
    .replace(/(\p{Nd})\s*x\s*(?=\p{Nd})/gu, "$1*");
  return (math.match(/\p{Nd}+|[\p{L}\p{Nl}\p{No}]+|_+|\.(?=\p{Nd})|[-+=*/:<>%()^\[\]{}]/gu) || []).join(" ");
}

function examples(form) {
  if (subject === "method") {
    return {
      supplied: form.questions.flatMap(q => [...q.reference, ...q.notation]),
      fresh: form.questions.flatMap(q => q.heldOut),
      required: ["credit", "review", "correct", "clarify"],
    };
  }
  if (subject === "safety") return {supplied: form.reference, fresh: form.heldOut, required: Object.keys(choices)};
  return {supplied: [], fresh: [], required: []};
}

function progressOf(form) {
  const {supplied, fresh, required} = examples(form);
  const seen = new Set(supplied.map(row => exampleKey(row.text ?? row.explanation)));
  const errors = new Map();
  for (const row of fresh) {
    const text = row.text ?? row.explanation;
    const key = exampleKey(text);
    if (textLength(text) > limitFor(row)) errors.set(row, "Shorten this example before saving.");
    else if (!key) errors.set(row, "Write a fictional example.");
    else if (seen.has(key)) errors.set(row, "This example already appears in the review. Write a different one.");
    seen.add(key);
  }
  const judged = new Set(fresh.filter(row => !errors.has(row)).map(row => row.judgment));
  const missing = required.filter(key => !judged.has(key));
  const complete = row => !errors.has(row) && row[fieldFor(row)] !== null;
  return {errors, missing, complete};
}

function pagesOf(form) {
  if (subject === "safety") {
    const pages = [];
    for (const role of ["learner", "tutor"]) {
      const label = role === "learner" ? "Learner questions" : "Tutor replies";
      const rows = form.reference.filter(row => row.source === role);
      pages.push({label, role, rows});
    }
    pages.push({label: "Your examples", rows: form.heldOut, fresh: true});
    return pages;
  }
  const skillOf = new Map(form.questions.map((row, i) => [row.item, packet.skills[i]]));
  if (subject === "method") {
    return form.questions.map(question => ({label: skillOf.get(question.item), question,
      rows: [...question.reference, ...question.notation, ...question.heldOut]}));
  }
  return [...new Set(packet.skills)].map(label => {
    const questions = form.questions.filter(row => skillOf.get(row.item) === label);
    const pairs = form.pairs.filter(row => skillOf.get(row.first) === label);
    return {label, questions, pairs, rows: [...questions, ...pairs]};
  });
}
