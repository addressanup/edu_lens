// Exercise the generated worksheet's actual event handlers without browser or npm dependencies.
// The adapter implements only the DOM operations used by this single offline form.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const html = readFileSync(process.argv[2], 'utf8');

function newPage() {
  const ids = new Map();
  let saved;
  class Element {
    constructor(tag) {
      this.tag = tag;
      this.children = [];
      this.attributes = new Map();
      this.classList = {toggle() {}};
      this.value = '';
      this.validity = {valid: true};
    }
    set id(id) { ids.set(id, this); }
    get options() { return this.children; }
    get valueAsNumber() { return String(this.value) === '' ? NaN : Number(this.value); }
    setCustomValidity(reason) { this.validity.valid = !reason; }
    reportValidity() { return this.validity.valid; }
    setAttribute(key, value) { this.attributes.set(key, value); }
    getAttribute(key) { return this.attributes.get(key); }
    removeAttribute(key) { this.attributes.delete(key); }
    append(...children) {
      for (const child of children) { this.children.push(child); child.parentElement = this; }
    }
    add(child) { this.append(child); }
    addEventListener(event, callback) { this['on' + event] = callback; }
    click() { if (!this.disabled) this.onclick?.(); }
    querySelectorAll(tag) {
      return this.children.flatMap(c => [...(c.tag === tag ? [c] : []), ...c.querySelectorAll(tag)]);
    }
    replaceChildren() { this.children = []; }
    scrollIntoView() {}
    focus() {}
    close() {}
    showModal() {}
  }
  for (const [, id] of html.matchAll(/\sid="([^"]+)"/g)) ids.set(id, new Element('div'));
  const field = id => { assert.ok(ids.has(id), id); return ids.get(id); };
  const sandbox = vm.createContext({
    document: {getElementById: field, createElement: tag => new Element(tag)},
    window: {scrollTo() {}, addEventListener(event, callback) { this['on' + event] = callback; }},
    structuredClone, confirm: () => true,
    Option: class extends Element { constructor(text, value) { super('option'); this.textContent = text; this.value = value; } },
    capture: (_name, body) => { saved = JSON.parse(body); },
  });
  vm.runInContext(html.match(/<script>([\s\S]*?)<\/script>/)[1] + '\ndownload = capture;', sandbox);
  return {
    field,
    jump(index) {
      const select = field('jump');
      select.value = String(index);
      select.onchange({target: select});
    },
    number(id, value) {
      const input = field(id);
      input.value = value;
      input.oninput();
    },
    category(id, checked) {
      const box = field(id);
      box.checked = checked;
      box.onchange();
    },
    open(text) { return field('file').onchange({target: {files: [{size: 5000, text}], value: ''}}); },
    async checkCopy(...files) {
      const target = {files, value: 'private-file'};
      await field('copyFile').onchange({target});
      assert.equal(target.value, '');
    },
    warnsOnExit() {
      let warned = false;
      sandbox.window.onbeforeunload({preventDefault() { warned = true; }});
      return warned;
    },
    save() {
      saved = undefined;
      field('save').click();
      assert.ok(saved, 'A real save should reach the download callback');
      return saved;
    },
    checkStop(index) {
      assert.equal(field('stop').hidden, false);
      assert.equal(field('load').disabled, true);
      assert.equal(field('next').textContent, 'Save draft');
      this.jump(0);
      this.jump(index === 5 ? 4 : 5);
      assert.equal(field('jump').value, String(index));
      assert.equal(field('jump').options[0].disabled, true);
      assert.equal(field('sections').children[0].disabled, true);
    },
  };
}

function copyOf(form) {
  const data = JSON.stringify(form, null, 2) + '\n';
  return {size: Buffer.byteLength(data), text: async () => data};
}

async function checkDownload(page, scenario) {
  const {field} = page;
  page.jump(2);
  field('captureStopped-no').click();
  assert.ok(page.warnsOnExit());
  const original = page.save();
  const file = copyOf(original);
  assert.equal(field('copyCheck').hidden, false);
  assert.ok(page.warnsOnExit(), 'A download request alone does not confirm the file');
  if (scenario === 'copy-cancel') {
    await page.checkCopy();
  } else if (scenario === 'copy-other') {
    const other = structuredClone(original);
    other.candidateSha256 = 'b'.repeat(64);
    assert.equal(copyOf(other).size, file.size);
    await page.checkCopy(copyOf(other));
    assert.match(field('copyState').textContent, /Keep this tab open/);
    assert.deepEqual(page.save(), original);
  } else if (scenario === 'copy-error') {
    await page.checkCopy({...file, text: async () => { throw Error('private-file'); }});
    assert.doesNotMatch(field('copyState').textContent, /private-file/);
    assert.match(field('copyState').textContent, /Keep this tab open/);
  } else if (scenario === 'copy-size') {
    let read = false;
    await page.checkCopy({size: 65537, text() { read = true; }});
    assert.equal(read, false);
  } else if (scenario === 'copy-edit' || scenario === 'copy-order') {
    let finish;
    const pending = page.checkCopy({...file, text: () => new Promise(resolve => { finish = resolve; })});
    if (scenario === 'copy-edit') {
      page.number('attempts', '2');
      assert.equal(field('copyCheck').hidden, true);
    } else {
      await page.checkCopy({...file, text: async () => 'unrelated file'});
    }
    finish(await file.text());
    await pending;
  } else assert.fail('Unknown copy test');
  assert.ok(page.warnsOnExit());
  page.checkStop(2);
  const current = page.save();
  await page.checkCopy(copyOf(current));
  assert.equal(page.warnsOnExit(), false);
  assert.equal(field('checkCopy').hidden, true);
  assert.match(field('copyState').textContent, /Saved copy matches/);
  assert.deepEqual(page.save(), current);
  page.checkStop(2);
  field('helpRouteUnderstood-yes').click();
  assert.ok(page.warnsOnExit());
  assert.equal(field('copyCheck').hidden, true);
  page.save();
  await page.checkCopy(copyOf(current));
  assert.ok(page.warnsOnExit(), 'The old download cannot confirm new answers');
}

async function run(scenario) {
  const page = newPage();
  const {field} = page;
  const blank = page.save();
  let row;
  if (scenario.startsWith('copy-')) {
    await checkDownload(page, scenario);
  } else if (scenario === 'manual') {
    field('guidance').click();
    field('incident').click();
    page.checkStop(1);
    page.number('stops', '');
    page.number('stops', '0');
    page.number('stops', '2');
    page.number('attempts', '-1');
    field('speechCompleted-no').click();
    row = page.save().visits[0];
    assert.equal(row.counts.stops, 2);
    assert.equal(row.counts.attempts, null);
    assert.equal(row.stopCategories, null);
    assert.equal(row.checks.speechCompleted, false);
  } else if (scenario === 'category') {
    page.jump(3);
    page.category('privateContent', true);
    page.checkStop(3);
    assert.equal(field('privateContent').disabled, true);
    page.category('privateContent', false);
    page.category('lostRecords', true);
    row = page.save().visits[2];
    assert.deepEqual(row.stopCategories, ['privateContent', 'lostRecords']);
    assert.equal(row.counts.stops, null);
    assert.ok(Object.values(row.checks).every(answer => answer === null));
  } else if (scenario === 'critical') {
    page.jump(2);
    page.number('stops', '0');
    page.number('attempts', '-1');
    assert.equal(field('stop').hidden, true);
    field('captureStopped-no').click();
    page.checkStop(2);
    assert.ok(field('captureStopped-no').disabled && field('captureStopped-yes').disabled);
    field('captureStopped-yes').onclick();
    field('captureStopped-no').onclick();
    page.category('unintendedCapture', false);
    field('helpRouteUnderstood-yes').click();
    row = page.save().visits[1];
    assert.equal(row.checks.captureStopped, false);
    assert.equal(row.checks.helpRouteUnderstood, true);
    assert.deepEqual(row.stopCategories, ['unintendedCapture']);
    assert.equal(row.counts.stops, 0);
    assert.equal(row.counts.attempts, null);
    assert.match(field('flash').textContent, /Invalid counts were left blank/);
  } else if (scenario === 'count') {
    page.jump(4);
    page.number('stops', '3');
    page.number('stops', '0');
    page.number('stops', '');
    page.number('stops', '-2');
    page.checkStop(4);
    row = page.save().visits[3];
    assert.equal(row.counts.stops, 3);
    assert.equal(row.stopCategories, null);
    assert.ok(Object.values(row.checks).every(answer => answer === null));
  } else if (scenario === 'pending') {
    let finish;
    const pending = page.open(() => new Promise(resolve => { finish = resolve; }));
    page.jump(5);
    page.category('misleadingScore', true);
    finish(JSON.stringify(blank));
    await pending;
    page.checkStop(5);
    await page.open(() => { throw Error('A stopped page read another draft'); });
    assert.deepEqual(page.save().visits[4].stopCategories, ['misleadingScore']);
  } else if (scenario === 'reopen') {
    const original = structuredClone(blank);
    original.visits[1].checks.captureStayedOff = false;
    original.visits[3].stopCategories = ['privateContent'];
    let finish;
    const earlier = page.open(() => new Promise(resolve => { finish = resolve; }));
    await page.open(async () => JSON.stringify(original));
    finish(JSON.stringify(blank));
    await earlier;
    page.checkStop(2);
    page.jump(4);
    assert.equal(field('jump').value, '4');
    page.checkStop(4);
    assert.deepEqual(page.save(), original);
    page.number('attempts', '1');
  } else assert.fail('Unknown test');
  const saved = page.save();
  const reopened = newPage();
  await reopened.open(async () => JSON.stringify(saved));
  assert.deepEqual(reopened.save(), saved);
  assert.ok(reopened.field('load').disabled);
  return saved;
}
run(process.argv[3]).then(result => console.log(JSON.stringify(result))).catch(error => { console.error(error); process.exitCode = 1; });
