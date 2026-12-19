/** @OnlyCurrentDoc */
// google-forms-intake.mjs で質問定義を埋め込んでから、既存フォームのバインドスクリプトに追加する。
var INTAKE_FORM_SCHEMA = /* INTAKE_SCHEMA */;

function configureIntakeForm() {
  var form = FormApp.getActiveForm();
  if (!form || form.getId() !== '1aZ7-6BDARS9QaUOMTT6S6hra8FjB6Ts8znByJvmJ78A') throw new Error('対象の相談フォームを確認してください。');
  var props = PropertiesService.getScriptProperties();
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) throw new Error('別の設定処理が実行中です。');
  try {
    var old = form.getItems();
    // 既存の回答と対応する質問IDを保つ。項目を削除せず、必要な質問だけを追加・配置する。
    var specs = [];
    INTAKE_FORM_SCHEMA.sections.forEach(function(section, index) {
      specs.push({ key:'section_'+index, title:section.title, type:index ? 'PAGE_BREAK' : 'SECTION_HEADER' });
      specs = specs.concat(section.items);
    });
    var resolved = {}, used = {};
    specs.forEach(function(spec) {
      var storedId = props.getProperty('INTAKE_ITEM_'+spec.key);
      var targetId = spec.existingId || storedId;
      var matches = old.filter(function(item) { return targetId ? String(item.getId()) === String(targetId) : item.getTitle() === spec.title; });
      if ((targetId && matches.length !== 1) || matches.length > 1) throw new Error('質問を確認してください: '+spec.title);
      if (matches.length) {
        var item = matches[0];
        if (String(item.getType()) !== spec.type || used[item.getId()]) throw new Error('既存の質問形式を確認してください: '+spec.title);
        resolved[spec.key]=item; used[item.getId()]=true;
      }
    });
    var unrecognized = old.filter(function(item) { return !used[item.getId()]; });
    if (unrecognized.length) throw new Error('未対応の既存項目があります: '+unrecognized.map(function(item){return item.getTitle();}).join(' / '));
    specs.forEach(function(spec, index) {
      var item = resolved[spec.key];
      if (!item) {
        if (spec.type === 'SECTION_HEADER') item = form.addSectionHeaderItem();
        else if (spec.type === 'PAGE_BREAK') item = form.addPageBreakItem();
        else if (spec.type === 'TEXT') item = form.addTextItem();
        else if (spec.type === 'PARAGRAPH_TEXT') item = form.addParagraphTextItem();
        else if (spec.type === 'CHECKBOX') item = form.addCheckboxItem();
        else if (spec.type === 'MULTIPLE_CHOICE') item = form.addMultipleChoiceItem();
        else throw new Error('未対応の質問形式: '+spec.type);
        // 中断からの再実行でも、作った質問を増殖させない。
        item.setTitle(spec.title);
        props.setProperty('INTAKE_ITEM_'+spec.key,String(item.getId()));
        item = form.getItemById(item.getId());
      }
      item.setTitle(spec.title).setHelpText(spec.help || '');
      var field = null;
      if (spec.type === 'TEXT') {
        field = item.asTextItem();
        if (spec.validation) {
          var validation = FormApp.createTextValidation();
          if (spec.validation === 'email') validation.requireTextIsEmail();
          if (spec.validation === 'url') validation.requireTextIsUrl();
          field.setValidation(validation.build());
        }
      } else if (spec.type === 'PARAGRAPH_TEXT') field = item.asParagraphTextItem();
      else if (spec.type === 'CHECKBOX' || spec.type === 'MULTIPLE_CHOICE') {
        field = spec.type === 'CHECKBOX' ? item.asCheckboxItem() : item.asMultipleChoiceItem();
        field.setChoiceValues(spec.options).showOtherOption(!!spec.other);
      }
      if (field) field.setRequired(!!spec.required);
      form.moveItem(item.getIndex(),index);
      props.setProperty('INTAKE_ITEM_'+spec.key,String(item.getId()));
      resolved[spec.key]=item;
    });
    props.setProperties({EMAIL_ITEM_ID:String(resolved.email.getId()),MESSAGE_ITEM_ID:String(resolved.message.getId()),NAME_ITEM_ID:String(resolved.name.getId()),SUBJECT_ITEM_ID:String(resolved.services.getId())});
    form.setDescription(INTAKE_FORM_SCHEMA.description);
    form.setShuffleQuestions(false).setProgressBar(true);
    form.setConfirmationMessage('ご相談を受け付けました。内容を確認し、ご入力のメールアドレスへご連絡します。');
    Logger.log('相談フォームの項目を設定しました。質問数: '+INTAKE_FORM_SCHEMA.sections.reduce(function(n,s){return n+s.items.length;},0));
    listFormFields();
  } finally { lock.releaseLock(); }
}
