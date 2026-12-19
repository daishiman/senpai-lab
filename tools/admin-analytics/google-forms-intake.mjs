// 質問定義の正本を、既存フォームに追加する Apps Script へ埋め込む。
import { readFileSync } from 'node:fs';
import schema from './intake-form.json' with { type: 'json' };
const template = readFileSync(new URL('./google-forms-intake.gs', import.meta.url), 'utf8');
process.stdout.write(template.replace('/* INTAKE_SCHEMA */', JSON.stringify(schema)));
