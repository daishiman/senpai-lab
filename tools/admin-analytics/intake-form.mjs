// 質問IDと回答の意味は intake-form.json、事業条件・対応AI・日程案内はサイト共通データを参照する。
import definition from './intake-form.json' with { type: 'json' };
import site from '../../site/src/data/site.json' with { type: 'json' };

const { initialConsultation, meeting, schedule } = site.contact;
const fieldHelp = {
  meeting: initialConsultation + meeting,
  candidate_1: schedule.candidateInstruction + '例：2026/12/22 10:00〜11:00（年月日と開始・終了時刻）。未定の場合は空欄で送信できます。',
  meeting_location: schedule.locationInstruction + '例：明石市〇〇町〇番地、またはJR明石駅周辺。オンライン・メールのみの場合は空欄で構いません。',
};

export const intakeForm = {
  ...definition,
  formId: '1aZ7-6BDARS9QaUOMTT6S6hra8FjB6Ts8znByJvmJ78A',
  sections: definition.sections.map(section => ({
    ...section,
    items: section.items.map(item => {
      if (item.key === 'ai_tools') {
        return { ...item, options: [...site.toolPolicy.tools, ...item.additionalOptions] };
      }
      return fieldHelp[item.key] ? { ...item, help: fieldHelp[item.key] } : item;
    }),
  })),
};

const lastSection = intakeForm.sections.length - 1;
const intakeFields = [
  ...intakeForm.sections.flatMap((section, sectionIndex) =>
    section.items.map((item, itemIndex) => ({ ...item, sectionIndex, itemIndex }))),
  ...intakeForm.retiredItems.map((item, index) => ({
    ...item, sectionIndex: lastSection,
    itemIndex: intakeForm.sections[lastSection].items.length + index, retired: true,
  })),
];
const intakeByTitle = new Map(intakeFields.flatMap(field =>
  [field.title, ...(field.previousTitles ?? [])].map(title => [title, field])));
const intakeById = new Map(intakeFields.flatMap(field =>
  [field.verifiedId, field.existingId].filter(id => id != null).map(id => [String(id), field])));
export const intakeByKey = new Map(intakeFields.map(field => [field.key, field]));

export function intakeField(answer) {
  return intakeById.get(String(answer?.id ?? '')) ?? intakeByTitle.get(answer?.title);
}

export function answerValue(value, separator = '\n') {
  if (Array.isArray(value)) return value.map(item => answerValue(item, '、')).join(separator);
  if (value !== null && typeof value === 'object') return JSON.stringify(value, null, 2);
  return String(value ?? '');
}

export function answerRecord(answer) {
  if (!answer || typeof answer !== 'object' || Array.isArray(answer)) {
    return { title: '項目名なし', value: answer };
  }
  const field = intakeField(answer);
  return {
    title: typeof answer.title === 'string' && answer.title.trim() ? answer.title : field?.title ?? (answer.id ? `項目ID ${answer.id}` : '項目名なし'),
    value: answer.value,
    field,
  };
}
