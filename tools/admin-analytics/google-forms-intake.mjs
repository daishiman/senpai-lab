// 質問定義の正本を、既存フォームに追加する Apps Script へ埋め込む。
import { readFileSync } from 'node:fs';
import { intakeForm as schema } from './intake-form.mjs';
const template = readFileSync(new URL('./google-forms-intake.gs', import.meta.url), 'utf8');
// 旧回答を管理画面で読むための定義は、公開フォームの設定コードへ入れない。
const { retiredItems, recognitionAliases, ...activeSchema } = schema;
process.stdout.write(template.replace('/* INTAKE_SCHEMA */', JSON.stringify(activeSchema)));
