// 別の読み取り専用OAuthを使用するMacランナーから、問い合わせ関連の受信だけを取り込む。
import { upsertContact } from '../../../tools/admin-analytics/contact-store.mjs';

const SENDER='manjumoto.daishi@senpai-lab.com';
const ID=/^[A-Za-z0-9_-]{1,300}$/;
const EMAIL=/^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;
const REF=/^<[^<>\s\x00-\x1f\x7f]{1,500}>$/;
const HEADERS={'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'};
const json=(body,status=200)=>new Response(JSON.stringify(body),{status,headers:HEADERS});
const ignored=()=>json({ok:true,ignored:true});
const sourceId=id=>`gmail:${id}`;

async function targets(d1) {
  const threads=await d1.prepare(`SELECT thread_id FROM contact_gmail_messages UNION SELECT d.thread_id FROM contact_reply_delivery d JOIN contact_replies r ON r.id=d.reply_id WHERE r.status='sent' AND d.mode='both' AND d.thread_id IS NOT NULL AND r.recipient<>?`).bind(SENDER).all();
  const sent=await d1.prepare(`SELECT DISTINCT r.provider_id FROM contact_replies r LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id
    WHERE r.status='sent' AND r.provider_id IS NOT NULL AND r.recipient<>? AND (d.mode IS NULL OR d.mode='both')`).bind(SENDER).all();
  const emails=await d1.prepare("SELECT DISTINCT email FROM contacts WHERE source='google_form' AND email IS NOT NULL AND email<>?").bind(SENDER).all();
  return json({ok:true,threadIds:(threads.results??[]).map(row=>row.thread_id),messageIds:(sent.results??[]).map(row=>row.provider_id),emails:(emails.results??[]).map(row=>row.email)});
}

async function related(d1, message, sender, labelId) {
  if (message.labels.includes(labelId)) return true;
  if (await d1.prepare("SELECT id FROM contacts WHERE source='google_form' AND email=? LIMIT 1").bind(sender).first()) return true;
  if (await d1.prepare(`SELECT thread_id FROM contact_gmail_messages WHERE thread_id=? UNION SELECT d.thread_id FROM contact_reply_delivery d JOIN contact_replies r ON r.id=d.reply_id
    WHERE d.thread_id=? AND r.status='sent' AND d.mode='both' AND r.recipient<>? LIMIT 1`).bind(message.threadId,message.threadId,SENDER).first()) return true;
  if (typeof message.relatedMessageId==='string' && ID.test(message.relatedMessageId)) {
    // 旧送信にはthreadIdがないため、ランナーがGmail APIで照合した既存の送信IDを受け取る。
    return Boolean(await d1.prepare(`SELECT r.id FROM contact_replies r LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id
      WHERE r.provider_id=? AND r.status='sent' AND r.recipient<>? AND (d.mode IS NULL OR d.mode='both') LIMIT 1`).bind(message.relatedMessageId,SENDER).first());
  }
  return false;
}

export async function onRequest({request,env}) {
  if (request.method!=='POST') return json({error:'Method not allowed'},405);
  const secret=env.CONTACT_GMAIL_INBOUND_SECRET;
  const labelId=env.CONTACT_GMAIL_INBOUND_LABEL_ID;
  if (typeof secret!=='string' || secret.length<32 || typeof labelId!=='string' || !labelId || !env.ADMIN_CONTACTS?.prepare) return json({error:'Gmail inbound not configured'},503);
  const provided=request.headers.get('X-Contact-Gmail-Inbound-Secret');
  if (typeof provided!=='string' || provided.length!==secret.length) return json({error:'Unauthorized'},401);
  let difference=0;
  for(let i=0;i<secret.length;i++) difference|=secret.charCodeAt(i)^provided.charCodeAt(i);
  if(difference) return json({error:'Unauthorized'},401);
  try {
    const bytes=await request.arrayBuffer();
    if(bytes.byteLength>100000) return json({error:'Request too large'},413);
    let body;
    try {body=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));} catch {return json({error:'Invalid JSON'},400);}
    if(!body || typeof body!=='object' || Array.isArray(body)) return json({error:'Invalid request'},400);
    const d1=env.ADMIN_CONTACTS;
    if(body.action==='targets') return await targets(d1);
    const message=body.message;
    if(body.action!=='ingest' || !message || typeof message.id!=='string' || !ID.test(message.id) || typeof message.threadId!=='string' || !ID.test(message.threadId) || typeof message.fromEmail!=='string' || !EMAIL.test(message.fromEmail.trim()) || message.fromEmail.length>254 || typeof message.receivedAt!=='string' || !Number.isFinite(Date.parse(message.receivedAt)) || !Array.isArray(message.labels) || message.labels.some(label=>typeof label!=='string') || typeof message.body!=='string' || message.body.length>10000) return json({error:'Invalid message'},400);
    const sender=message.fromEmail.trim().toLowerCase();
    const automated=typeof message.autoSubmitted==='string' && message.autoSubmitted.trim() && message.autoSubmitted.toLowerCase().trim()!=='no';
    if(sender===SENDER || message.labels.some(label=>['SENT','DRAFT','SPAM','TRASH'].includes(label)) || automated || /(?:^|[-_.+])no[-_.]?reply(?:[@+._-])|^(?:mailer-daemon|postmaster|notifications?)[@+]/i.test(sender)) return ignored();
    if(!await related(d1,message,sender,labelId)) return ignored();
    const result=await upsertContact(d1,{
      source:'manual',source_id:sourceId(message.id),email:sender,name:typeof message.fromName==='string'?message.fromName.slice(0,500):'',subject:typeof message.subject==='string'?message.subject.slice(0,500):'',body:message.body,received_at:message.receivedAt,
      metadata:{受信経路:'Gmail',gmailMessageId:message.id,gmailThreadId:message.threadId,rfcMessageId:typeof message.rfcMessageId==='string'&&REF.test(message.rfcMessageId)?message.rfcMessageId:null},
    });
    await d1.prepare('INSERT OR IGNORE INTO contact_gmail_messages(message_id,contact_id,thread_id) VALUES (?,?,?)').bind(message.id,result.id,message.threadId).run();
    return json({ok:true,...result});
  }catch{return json({error:'Gmail inbound failed'},500);}
}
