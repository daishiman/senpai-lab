import assert from 'node:assert/strict';
import test from 'node:test';
import vm from 'node:vm';
import { intakeForm as schema } from './intake-form.mjs';

const formId = '1aZ7-6BDARS9QaUOMTT6S6hra8FjB6Ts8znByJvmJ78A';

test('公開フォームの設定コードを生成し、廃止済み日程質問を復活させず4区分を設定・再実行できる', async () => {
  let script = '';
  const originalWrite = process.stdout.write;
  try {
    process.stdout.write = (chunk) => { script += String(chunk); return true; };
    await import('./google-forms-intake.mjs');
  } finally {
    process.stdout.write = originalWrite;
  }
  assert.ok(script.startsWith('/** @OnlyCurrentDoc */'));
  assert.doesNotMatch(script, /\/\* INTAKE_SCHEMA \*\//);
  assert.doesNotMatch(script, /旧日程項目（回答履歴保存用）|面談しやすい曜日|面談しやすい時間帯/);

  const items = [];
  const properties = new Map();
  let nextId = 100;
  let released = 0;
  const add = (type, id = nextId++, title = '') => {
    const item = {
      id, title, type, help: '', required: false,
      getId() { return this.id; }, getTitle() { return this.title; }, getType() { return this.type; },
      getIndex() { return items.indexOf(this); },
      setTitle(value) { this.title = value; return this; },
      setHelpText(value) { this.help = value; return this; },
      setRequired(value) { this.required = value; return this; },
      setValidation(value) { this.validation = value; return this; },
      setChoiceValues(value) { this.choices = Array.from(value); return this; },
      showOtherOption(value) { this.other = value; return this; },
      asTextItem() { return this; }, asParagraphTextItem() { return this; },
      asCheckboxItem() { return this; }, asMultipleChoiceItem() { return this; },
      asPageBreakItem() { return this; },
      setGoToPage(value) { this.navigation = value; return this; },
    };
    items.push(item);
    return item;
  };
  add('PARAGRAPH_TEXT', 1360116114, '相談したいこと');
  add('TEXT', 1860346062, '返信用メールアドレス');
  const recognition = schema.sections[3].items.find(item => item.key === 'recognition_paths');
  add('CHECKBOX', recognition.verifiedId, recognition.title);
  const renamed = schema.sections[1].items[0];
  add(renamed.type, renamed.verifiedId, renamed.previousTitles[0]);
  const form = {
    getId: () => formId, getItems: () => [...items], getItemById: id => items.find(item => item.id === id),
    addSectionHeaderItem: () => add('SECTION_HEADER'), addPageBreakItem: () => add('PAGE_BREAK'),
    addTextItem: () => add('TEXT'), addParagraphTextItem: () => add('PARAGRAPH_TEXT'),
    addCheckboxItem: () => add('CHECKBOX'), addMultipleChoiceItem: () => add('MULTIPLE_CHOICE'),
    moveItem(from, to) { assert.equal(typeof from, 'number'); items.splice(to, 0, items.splice(from, 1)[0]); },
    setDescription(value) { this.description = value; return this; },
    setShuffleQuestions(value) { this.shuffle = value; return this; },
    setProgressBar(value) { this.progress = value; return this; },
    setConfirmationMessage(value) { this.confirmation = value; return this; },
  };
  const sandbox = {
    FormApp: {
      getActiveForm: () => form,
      PageNavigationType: { SUBMIT: 'SUBMIT' },
      createTextValidation: () => ({
        requireTextIsEmail() { this.kind = 'email'; return this; },
        requireTextIsUrl() { this.kind = 'url'; return this; },
        requireTextMatchesPattern(pattern) { this.kind = 'hour-slot'; this.pattern = pattern; return this; },
        setHelpText(value) { this.help = value; return this; },
        build() { return this.pattern ? {kind:this.kind,pattern:this.pattern} : this.kind; },
      }),
    },
    PropertiesService: { getScriptProperties: () => ({
      getProperty: key => properties.get(key) ?? null,
      setProperty: (key, value) => properties.set(key, value),
      setProperties: entries => Object.entries(entries).forEach(([key, value]) => properties.set(key, value)),
    }) },
    LockService: { getScriptLock: () => ({ tryLock: () => true, releaseLock: () => { released++; } }) },
    Logger: { log: () => {} }, listFormFields: () => {},
  };
  vm.runInNewContext(script, sandbox);
  const expected = schema.sections.flatMap((section, index) => [
    { title: section.title, type: index ? 'PAGE_BREAK' : 'SECTION_HEADER' }, ...section.items,
  ]);
  assert.equal(expected.length, 26);
  assert.equal(expected.at(-1).key, 'additional_questions');
  assert.equal(expected.at(-1).required, false);
  assert.equal(expected.at(-2).key, 'recognition_paths');
  assert.equal(expected.at(-2).type, 'CHECKBOX');
  assert.equal(expected.at(-2).required, false);
  assert.equal(expected.at(-2).verifiedId, 1479018867);
  sandbox.configureIntakeForm();
  assert.equal(items.length, expected.length);
  for (const [index, spec] of expected.entries()) {
    const item = items[index];
    assert.equal(item.type, spec.type);
    assert.equal(item.title, spec.title);
    assert.equal(item.required, Boolean(spec.required));
    if (spec.existingId) assert.equal(item.id, spec.existingId);
    if (spec.options) {
      assert.deepEqual(item.choices, spec.options);
      assert.equal(item.other, Boolean(spec.other));
    }
    if (spec.validation === 'hour-slot') {
      assert.equal(item.validation.kind, 'hour-slot');
      const pattern = new RegExp(item.validation.pattern);
      assert.ok(pattern.test('2026/12/22 10:00〜11:00'));
      assert.ok(!pattern.test('2026/12/22 10:30〜11:30'));
      assert.ok(!pattern.test('2026/12/22 10:00〜12:00'));
    } else if (spec.validation) assert.equal(item.validation, spec.validation);
  }
  assert.equal(properties.get('EMAIL_ITEM_ID'), '1860346062');
  assert.equal(properties.get('MESSAGE_ITEM_ID'), '1360116114');
  assert.equal(properties.get('NAME_ITEM_ID'), String(items[1].id));
  assert.equal(properties.get('SUBJECT_ITEM_ID'), String(items[7].id));
  assert.equal(form.description, schema.description);
  assert.match(form.confirmation, /お問い合わせいただき、ありがとうございます/);
  assert.doesNotMatch(form.confirmation, /回答内容の控え/);
  assert.doesNotMatch(form.description, /回答内容の控え/);
  assert.equal(items[7].id, renamed.verifiedId);
  assert.equal(items.at(-2).id, recognition.verifiedId);
  assert.equal(form.shuffle, false);
  assert.equal(form.progress, true);
  assert.ok(items.every(item => !schema.retiredItems.some(spec => spec.verifiedId === item.id)));
  const pattern = new RegExp(items.find(item=>item.validation?.kind==='hour-slot').validation.pattern);
  // 対象年の全日付候補と時刻枠を検証する。
  for (let year=2000; year<=2099; year++) {
    for (let month=1; month<=12; month++) {
      for (let day=1; day<=31; day++) {
        const date = [year,String(month).padStart(2,'0'),String(day).padStart(2,'0')].join('/');
        const valid = day <= new Date(Date.UTC(year,month,0)).getUTCDate();
        assert.equal(pattern.test(date+' 10:00〜11:00'), valid, date);
      }
    }
  }
  for(let hour=0;hour<24;hour++){
    const pad=n=>String(n).padStart(2,'0');
    assert.ok(pattern.test(`2026/12/22 ${pad(hour)}:00〜${pad(hour+1)}:00`));
    assert.ok(!pattern.test(`2026/12/22 ${pad(hour)}:00〜${pad(hour+2)}:00`));
  }
  assert.ok(!pattern.test('2026/12/22 24:00〜25:00'));
  const ids = items.map(item => item.id);
  properties.set('FORM_RECEIPT_FROM','2026-12-20T00:00:00.000Z');
  sandbox.configureIntakeForm();
  assert.equal(form.confirmation, schema.confirmation+'\n'+schema.receiptNotice);
  assert.equal(form.description, schema.description+'\n'+schema.receiptNotice);
  assert.deepEqual(items.map(item => item.id), ids);
  assert.equal(released, 2);

  // 廃止前のフォームを誤って再設定しても、旧回答に対応する質問を勝手に削除しない。
  const retired = schema.retiredItems[0];
  add(retired.type, retired.verifiedId, retired.title);
  assert.throws(() => sandbox.configureIntakeForm(), /未対応の既存項目/);
  assert.deepEqual(items.slice(0, -1).map(item => item.id), ids);
  assert.equal(released, 3);
});
