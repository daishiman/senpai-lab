import { recordingRules } from './youtube-rules.mjs';

import { taskMinutes, comparePeriod } from '../../site/src/lib/ai-estimate.mjs';

// Admin and the portable HTML use the same renderer. Keep private drafts out of the bundle.
export const studioScript = String.raw`(function youtubeStudio() {
  const root=document.getElementById('studioYt');
  if (!root) return;
  const embedded=document.getElementById('youtube-catalog');
  const local=Boolean(embedded);
  const storage='senpai.recordings.1';
  const endpoint='/admin/analytics/?view=youtube&format=json';
  const esc=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[x]);
  const norm=s=>String(s).normalize('NFKC').replace(/\s+/g,'').toLowerCase();
  const fmt=n=>Number(n.toFixed(1));
  const dayText=s=>new Date(s).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo',year:'numeric',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
  const el=id=>root.querySelector('#yt-'+id);
  const isPlan=ob=>Boolean(ob.details)||ob.volume!=null;
  // Wrangler は関数名を保持する __name を Worker の外側で定義する。
  // ここで埋め込む検証関数だけをブラウザーで動かすため、命名用の処理は不要。
  const __name = fn => fn;
  const { validBackup, guideLabels }=(${recordingRules})();
  const primaryFilters=[
    ['sector','業種から探す','industry',true],
    ['job','職種から探す','jobs',true],
    ['topic','課題','theme']
  ];
  const otherFilters=[
    ['score','社内試算','score'],
    ['scope','対象と収録の判断','scope'],
    ['entry','受付の手段','entryGroup'],
    ['target','企業との対応','companyMatch'],
    ['margin','件数が少ない月','margin'],
    ['method','取り組み方','form']
  ];
  const categories=[...primaryFilters,...otherFilters];
  const blankFilters={kw:'',...Object.fromEntries(categories.map(([key])=>[key,'']))};
  const filters={...blankFilters,state:'todo'};
  function resetFilters(overrides={}) {
    Object.assign(filters,blankFilters,overrides);
  }
  let collection=[],log=[],focus='',pending=false,limit=35;
  const eventsByPlan=new Map();
  const state=t=>eventsByPlan.get(t.id)?.[0] || {done:t.done,previous:'',measurement:null};
  const status=t=>state(t).done?'収録済み':'未収録';
  const today=()=>new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Tokyo'});
  const filmingLabel=e=>e.done&&e.recordedOn?'撮影日 '+e.recordedOn:'';
  const msg=s=>{el('status').textContent=s};
  const activePlan=()=>collection.find(u=>u.id===focus);
  function workflow(t) {
    const w=t.workflow;
    if (typeof w?.problem==='string' && Array.isArray(w.connections) && Array.isArray(w.steps)) return w;
    if (t.pain && typeof t.hop==='string') {
      return {problem:t.pain, connections:[], steps:t.hop.split('→').map(step=>step.trim())};
    }
    return null;
  }

  function agentGuide(items) {
    if (!items.length) return '';
    const render=(label,value)=>'<li><strong>'+esc(label)+'</strong><span>'+esc(value)+'</span></li>';
    return '<section class="yt-guide"><h3>AIエージェントの組み方（例）</h3><ol>'+
      items.map((item,i)=>render(guideLabels[i],item)).join('')+'</ol></section>';
  }
  function workflowCard(w) {
    if (!w) return '';
    const heading=w.proposal?'想定する課題':'現場の課題';
    const tools=w.connections.map(tool=>'<li>'+esc(tool)+'</li>').join('');
    const guide=agentGuide(w.agent??[]);
    const steps=w.steps.map(step=>'<li>'+esc(step)+'</li>').join('');
    return '<section class="workflow"><h3>'+heading+'</h3><p>'+esc(w.problem)+'</p>'+
      (w.proposal?'<small>タイトルをもとにした活用案です。</small>':'')+
      guide+
      (tools?'<h3>つなぐツール・帳票</h3><ol class="systems">'+tools+'</ol>':'')+
      (guide?'<details><summary>元の業務手順を見る</summary>':'<h3>AIと人の役割・完了までの流れ</h3>')+
      '<ol class="process">'+steps+'</ol>'+(guide?'</details>':'')+'</section>';
  }
  function dataKey(row) {
    const w=workflow(row);
    const terms=w?[w.problem,...w.connections,...w.steps,...(w.agent??[])].join(' '):'';
    return norm([row.id,row.title,terms,row.role,row.idea,row.section,row.theme,w?.problem===row.pain?'':row.pain,row.question,row.terms,row.form,row.refdate,row.watch,state(row).recordedOn,row.jobs?.join(' '),row.industry.join(' ')].join(' '));
  }
  function matched(t,words) {
    if (filters.state!=='all' && state(t).done!==(filters.state==='done')) return false;
    for(const [key,,field,multiple] of categories) {
      const value=filters[key];
      if (value && !(multiple?t[field]?.includes(value):t[field]===value)) return false;
    }
    if(!words.length) return true;
    const content=dataKey(t);
    return words.every(word=>content.includes(word));
  }
  const order=(x,y)=>{
    if (filters.state==='done') {
      const date=t=>state(t).recordedOn || '';
      return date(y).localeCompare(date(x)) || (y.refdate||'').localeCompare(x.refdate||'') || x.id.localeCompare(y.id);
    }
    const priority=t=>t.details?-99:t.firstGroup?-8:t.pair?((t.reserveOK?-3:0)-(t.targetCount>0?1:0)):t.score==='日常の候補'?0:t.score==='集中日の候補'?1:2;
    return Number(state(x).done)-Number(state(y).done)||priority(x)-priority(y)||(x.firstGroup||100)-(y.firstGroup||100)||x.id.localeCompare(y.id);
  };
  function saveCopy(name,obj) {
    const url=URL.createObjectURL(new Blob([JSON.stringify(obj)],{type:'application/json'}));
    const a=document.createElement('a');
    a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
  }
  async function remote(data) {
    const req=data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{};
    const reply=await fetch(endpoint,{...req,cache:'no-store',credentials:'same-origin'});
    if (reply.status===409) throw new Error('別の画面から変更されています。再読込して最新のチェックを確認してください。');
    if (reply.status===403 || reply.redirected) throw new Error('管理画面にログインし直してください。');
    if (!reply.ok) throw new Error('管理用データを保存・読込できませんでした。');
    return reply.json();
  }
  const taskMinutes=${taskMinutes.toString()};
  const comparePeriod=${comparePeriod.toString()};
  const math=(jobs,bef,aft,extra,days)=>taskMinutes(jobs,bef,aft,extra)*days/20;
  const labelTime=n=>n<30?'30分未満':n<=60?'30〜60分':'60分超';
  const signed=n=>n<0?fmt(-n)+'分増':fmt(n)+'分減';
  const measuredMinutes=m=>(m.before-m.after-m.extra)/m.workdays;
  function totals(t) {
    const item=state(t).measurement;
    return item?measuredMinutes(item):null;
  }
  function setData(data,writeLocal=false) {
    if (!Array.isArray(data?.history) || !validBackup(data,{allowEmpty:true})) throw Error('データの形式か企画番号が正しくありません。');
    if (writeLocal) localStorage.setItem(storage,JSON.stringify(data.history));
    // 履歴は新しい順。台本ごとに先頭の状態と変更履歴を同じ順序で参照する。
    collection=data.rows;log=data.history;
    eventsByPlan.clear();
    for(const event of log){
      if(!eventsByPlan.has(event.id))eventsByPlan.set(event.id,[]);
      eventsByPlan.get(event.id).push(event);
    }
  }
  function fromLocal() {
    const pack=JSON.parse(embedded.textContent);
    let raw;
    try { raw=localStorage.getItem(storage); }
    catch { msg('このブラウザでは保存領域を使えません。設定をご確認ください。'); }
    return {rows:pack,history:raw?JSON.parse(raw):[]};
  }
  function refreshInfo() {
    const count=collection.filter(t=>state(t).done).length;
    el('sums').textContent='全 '+collection.length+'本　／　未収録 '+(collection.length-count)+'本　／　収録済み '+count+'本　／　実測済み '+collection.filter(t=>state(t).measurement).length+'本';
  }
  function choices([key,title,field,multiple]) {
    const values=collection.flatMap(row=>multiple?row[field]||[]:[row[field]]);
    const opts=Array.from(new Set(values.filter(Boolean))).sort((a,b)=>a.localeCompare(b,'ja'));
    const any=key==='sector'?'すべての業種':'すべて';
    return '<label>'+esc(title)+'<select data-filter="'+key+'"><option value="">'+any+'</option>'+opts.map(x=>'<option>'+esc(x)+'</option>').join('')+'</select></label>';
  }
  function setup() {
    const expanded=el('filters').querySelector('details')?.open ||
      otherFilters.some(([key])=>filters[key]);
    el('filters').innerHTML=primaryFilters.map(choices).join('')+
      '<label>キーワード検索<input type="search" data-filter="kw" placeholder="課題、LINE、受注表、台本ID…"></label>'+
      '<details class="moreFilters"'+(expanded?' open':'')+'><summary>その他の絞り込み</summary><div class="pan">'+
      otherFilters.map(choices).join('')+'</div></details>';
    for (const e of root.querySelectorAll('[data-filter]')) e.value=filters[e.dataset.filter];
    refreshInfo();
  }
  function renderList() {
    const words=filters.kw.trim().split(/\s+/).filter(Boolean).map(norm);
    const list=collection.filter(t=>matched(t,words)).sort(order);
    const scope=filters.state==='all'?'すべて':filters.state==='done'?'収録済み':'未収録';
    el('size').textContent=scope+' '+list.length+'本';
    for (const elem of root.querySelectorAll('[data-tab]')) {
      elem.classList.toggle('chosen',filters.state===elem.dataset.tab);
      elem.setAttribute('aria-pressed',String(filters.state===elem.dataset.tab));
    }
    if (!list.some(t=>t.id===focus)) {
      // 保存直後に別の台本のチェック欄を同じ位置へ出さない。
      focus='';
      el('split').classList.remove('open');
    }
    limit=Math.max(limit,list.findIndex(t=>t.id===focus)+1);
    el('list').innerHTML=list.slice(0,limit).map(t=>{
      const s=state(t);
      const w=workflow(t);
      const preview=t.notes?.[2]?.[1]?.[0] || (isPlan(t)?'試算 '+fmt(t.day)+'分／日平均　'+(t.margin||t.score):'ノート日付 '+t.refdate);
      return '<button class="entry'+(s.done?' recorded':'')+(t.id===focus?' chosen':'')+'" data-pick="'+esc(t.id)+'">'+
        '<span class="itemHead"><span class="flag">'+(s.done?'✓ 収録済み':'○ 未収録')+'</span><small>'+esc(t.id+'　'+t.theme)+'</small></span>'+
        '<b>'+esc(t.title)+'</b><small>'+esc(w?(w.proposal?'活用案　':'課題　')+w.problem:preview)+'</small>'+(filmingLabel(s)?'<small>'+esc(filmingLabel(s))+'</small>':'')+'</button>';
    }).join('')+(limit<list.length?'<button id="yt-more">さらに表示</button>':'')+
      (!list.length?'<p class="note">該当する企画がありません。業種や収録状況を変更してください。</p>':'');
    return list.length;
  }

  function companyCase(t) {
    const d=t.details;
    const amount=(name,label,value,hi=100000000,step=1)=>
      '<label>'+esc(label)+'<input type="number" required min="0" max="'+hi+'" step="'+step+'" name="'+name+'" value="'+value+'"></label>';
    const group=d.roles.map((r,i)=>{
      const [,a,b,c,x,y,z,e]=r.raw;
      return '<fieldset><legend>'+esc(r.group)+'</legend><p>① '+esc(r.job1)+'　② '+esc(r.job2)+'</p><div class="nums">'+
        amount('people'+i,'人数',d.roi.division[i],100)+
        amount('jobsA'+i,'① 件／人日',a,1000,0.01)+amount('diffA'+i,'① 1件の短縮分',b-c,600,0.1)+
        amount('jobsB'+i,'② 件／人日',x,1000,0.01)+amount('diffB'+i,'② 1件の短縮分',y-z,600,0.1)+
        amount('cost'+i,'追加実働分／人日',e,600,0.1)+'</div></fieldset>';
    }).join('');
    const costs=amount('all','全従業員数',60,10000)+amount('working','月の勤務日数',20,31)+
      amount('fee','支援月額（円）',598000)+amount('tools','ツール月額合計（円）',60000)+
      amount('setup','初期費と社内の準備費（円）',120000)+amount('hour','1時間の回収単価（円）',3000)+
      amount('part','金額に変わる割合（%）',50,100,0.1)+amount('months','効果が出る月数の合計',4.5,6,0.1);
    return '<form data-calc="company"><h3>全員の作業と6か月の採算</h3><p>取材用の仮説。50〜100人のうち、全員が毎日関わる場合だけ検討。実測は未確認です。</p>'+
      '<div class="nums">'+costs+'</div><p class="note">標準例は税抜。初月0、2か月目5割、以降4か月は通常稼働で計4.5か月分。人件費が変わらず追加の粗利もないときは金額に変わる割合を0にします。</p>'+
      '<details><summary>3つの担当区分で人数・件数を変える</summary><p>全員を1回ずつ数え、兼務は一つの区分にまとめます。処理ゼロの日も含む1日平均で入力。返信待ち、二重計上、別の企画との合算を除きます。</p>'+
      group+'</details><output aria-live="polite"></output><button type="reset">試算例に戻す</button><p class="note">入力した見積と件数はこの画面だけの計算です。合計のほか、全員の実働と追加の手戻り、無関係な職種の有無を確かめます。</p></form>';
  }
  function companyNet(n) {
    const groups=[0,1,2].map(i=>({
      count:n['people'+i],
      save:taskMinutes(n['jobsA'+i],n['diffA'+i],0,n['cost'+i])+taskMinutes(n['jobsB'+i],n['diffB'+i],0,0),
    }));
    const total=groups.reduce((a,g)=>a+g.count,0);
    if(!n.all||!n.working||!n.fee)return '全従業員、勤務日数、支援月額の入力を確認してください。';
    if(total!==n.all)return '内訳は'+total+'人、従業員は'+n.all+'人。兼務、未利用者、数え漏れを確認してから判定します。';
    if(groups.some(g=>g.count===0||g.save>480))return '3区分の件数と人数を確認してください。1人の実働を重ねていないかも確認します。';
    const hours=groups.reduce((v,g)=>v+g.count*g.save,0)*n.working/60;
    const {cost,monthlyHoursGoal,value,diff}=comparePeriod(hours,n.hour,n.part,n.months,n.fee,n.tools,n.setup);
    const low=Math.min(...groups.map(g=>g.save));
    const high=Math.max(...groups.map(g=>g.save));
    const label=n.all<50||n.all>100?'人数が想定範囲外':low<30?'30分に届かない区分あり':high>60?'60分を超える区分あり。重複を確認':diff<0?'6か月では費用を回収できません':'試算上は条件内。全員の実測と金額の確認が必要です';
    const yen=k=>Math.round(k).toLocaleString('ja-JP')+'円';
    return label+'。区分別 '+groups.map(g=>fmt(g.save)).join(' ／ ')+'分、通常月'+fmt(hours)+'時間。6か月の費用 '+yen(cost)+'、金額に換えられる効果 '+yen(value)+'、差額 '+yen(diff)+
      (monthlyHoursGoal?'。回収に必要な通常月の短縮は計'+Math.ceil(monthlyHoursGoal*10)/10+'時間以上。':'。支出減や粗利が増える根拠を確認してください。');
  }

  function editor(t,real) {
    const s=state(t);
    const vals=real?s.measurement||{}:t;
    const paired=Boolean(t.pair);
    const keys=real?[['count','期間の件数'],['before','改善前の合計分'],['after','改善後の合計分'],['extra','追加確認の合計分'],['workdays','比較した勤務日数']]:
      paired?[['volume','① 月の件数'],['old','① 現在の分 / 件'],['new','① 改善後の分 / 件'],
        ['volumeB','② 月の件数'],['oldB','② 現在の分 / 件'],['newB','② 改善後の分 / 件'],
        ['check','確認・保守の分 / 月'],['days','月の勤務日数']]:
      [['volume','件数 / 対象日'],['old','従来の分 / 件'],['new','変更後の分 / 件'],['check','追加確認分 / 日'],['days','月の対象日数']];
    return '<form data-calc="'+(real?'fact':'plan')+'"><div class="nums">'+keys.map(([key,n])=>
      '<label>'+esc(n)+'<input name="'+key+'" type="number" required min="'+(['workdays','count','before','days'].includes(key)?1:0)+
      '" step="'+(['count','volume','volumeB','workdays','days'].includes(key)?1:0.1)+'" max="'+(['days','workdays'].includes(key)?31:10000)+'" value="'+esc(vals[key]??'')+'"></label>').join('')+
      '</div><output aria-live="polite"></output>'+(real?'<button type="submit" class="call">実測を保存</button>':'<button type="reset">想定に戻す</button>')+'</form>';
  }
  function validInputs(form) {
    return Array.from(form.querySelectorAll('input')).every(field=>field.value.trim()!=='' && field.validity.valid);
  }
  function calculation(form) {
    const n=Object.fromEntries([...new FormData(form)].map(([k,v])=>[k,Number(v)]));
    if(form.dataset.calc==='company'){
      const valid=validInputs(form);
      form.querySelector('output').textContent=valid?companyNet(n):'件数と時間、費用を確認してください。';
      return;
    }
    const real=form.dataset.calc==='fact';
    const paired='volumeB' in n;
    const savings=(n.old-n.new)*n.volume+(n.oldB-n.newB)*n.volumeB-n.check;
    const net=paired?savings/n.days:real?measuredMinutes(n):math(n.volume,n.old,n.new,n.check,n.days);
    const s=real?'実測値　':'試算　';
    const message=s+'担当者の参考値 '+signed(net)+'（'+labelTime(net)+'）';
    form.querySelector('output').textContent=validInputs(form)&&Number.isFinite(net)?
      message+(real&&net<30?'　時短の目標に届いていません':'')+(paired?' ／ 月合計 '+signed(savings)+(net<30?'　この条件は30分を下回ります':''):real?'':' ／ 対象日は'+signed((n.old-n.new)*n.volume-n.check)):'件数と作業時間を入力してください';
    return n;
  }
  function showPlan(t) {
    const v=state(t),saved=totals(t);
    let view='<button type="button" id="yt-back" class="backBtn">一覧へ戻る</button>'+
      '<p class="head">'+esc(t.id+'　／　'+t.theme)+'</p><h2>'+esc(t.title)+'</h2>'+
      '<div class="yt-controls"><label class="tick"><input type="checkbox" id="yt-shot" '+(v.done?'checked':'')+'>'+esc(t.id)+' '+(v.done?'収録済み':'この1本を収録済みにする')+'</label>'+
      (v.done?'<form id="yt-date" class="row"><label>撮影日 <input type="date" id="yt-filmed" min="2005-01-01" max="'+today()+'" value="'+esc(v.recordedOn)+'"></label>'+
        '<button type="submit">日付を保存</button></form>':'')+
      '<span class="note">'+esc(v.at?dayText(v.at)+' 更新':t.done?'文字起こしを確認済み':'チェックすると撮影日も保存')+'</span></div>';
    if (t.watch && /^https:\/\/youtu\.be\/[\w-]{11}$/.test(t.watch))view+='<p class="links"><a target="_blank" rel="noreferrer" href="'+esc(t.watch)+'">YouTubeで開く ↗</a></p>';
    const card=workflow(t);
    const sameSteps=card?.steps.join(' → ')===t.hop;
    view+=workflowCard(card);
    const parts=t.notes||[];
    const cue=parts.map(([heading,points],i)=>{
      const label='<h4>'+esc(heading.replace(/：$/,''))+'</h4>';
      let content='<ul class="textarr">'+points.map(l=>'<li>'+esc(l)+'</li>').join('')+'</ul>';
      if(i===0)content='<p>'+esc(points[0])+'</p>';
      if(i===1)content='<p>'+esc(points[0])+'</p><p>'+points.slice(1).map(esc).join('<br>')+'</p>';
      return '<section class="cue">'+label+content+'</section>';
    }).join('');
    view+='<article class="qr" id="yt-outline" tabindex="-1"><h3>'+(parts.length?'【動画全体】':'収録記録')+'</h3>'+(cue||'<p>'+esc(t.script)+'</p>')+'</article>';
    let memo='';
    // Keep the speaking cues intact. Only omit identical sentences from the private production notes.
    const said=new Set(parts.flatMap(([,points])=>points));
    const additional=(label,value)=>value && !said.has(value)?'<p><strong>'+label+'</strong>　'+esc(value)+'</p>':'';
    if (t.details) {
      memo+='<div class="box"><h3>'+esc(t.scope)+'</h3>'+(sameSteps?'':'<p>'+esc(t.hop)+'</p>')+'<p><strong>'+esc(t.summary)+'</strong></p><p>'+esc(t.threshold)+'</p></div>'+companyCase(t);
    } else if (isPlan(t)) {
      if(t.scope)memo+='<div class="tip"><b>'+esc(t.scope)+' ／ 単独の収録は保留</b><p>'+esc(t.scopeReason)+'</p><button type="button" data-enterprise="'+esc(t.relatedWhole)+'">全社の企画 '+esc(t.relatedWhole)+' を開く</button></div>';
      if (t.hop) {
        const example=additional('実演する一件',t.scene)+additional('最後の確認',t.final);
        if (!sameSteps || example) memo+='<section class="links"><h3>この回でつなぐ仕事</h3>'+
          (sameSteps?'':'<p>'+esc(t.hop)+'</p>')+example+'</section>';
      }
      if(t.pair&&!t.scope)memo+='<p class="links"><strong>'+esc(t.summary)+'</strong><br>'+esc(t.margin)+' ／ '+esc(t.companyMatch||'')+'</p>';
      memo+='<div class="who note">'+esc(t.role)+' ／ '+esc((t.jobs||[]).join('、'))+'<br>'+esc(t.industry.join('、'))+'</div><div class="qr">'+
      (card?.problem===t.pain?'':'<h3>困っていること</h3><p>'+esc(t.pain)+'</p>')+additional('最初の取り組み',t.reform)+'</div>'+
      '<div class="tip"><b>想定例　'+esc(t.example)+'</b><br>'+esc(t.math)+'<br>'+esc(t.frequency)+(t.pair?'<br>'+esc(t.threshold):'')+'<br><b>'+esc(t.score)+'</b>　'+esc(t.form)+'</div>'+
      '<p class="note">試算の件数と日数は仮定です。同じ担当者の実働で測り、確認や手直しの追加時間を一度だけ引きます。</p>'+
      '<details><summary>うちの件数で試算する</summary><p class="note">初期条件は月20勤務日です。試算の変更はこの画面だけに反映されます。</p>'+(t.pair?'<p>① '+esc(t.pair[0][0])+'<br>② '+esc(t.pair[1][0])+'</p><p class="note">担当が違う作業は件数を0にします。二つの工程で同じ時間を二度計上しません。</p>':'')+editor(t,false)+'</details>'+
      '<details'+(saved!==null?' open':'')+'><summary>実測記録'+(saved===null?'を残す':'　1人1日 '+signed(saved))+'</summary><p class="note">同じ人の同じ件数を前後で比較します。変更後の合計に含めた確認は追加欄に入れません。発生しなかった勤務日も含めます。</p>'+editor(t,true)+'</details>'+
      '<div class="qr">'+additional('何が変わるか',t.plan)+
      additional('手順の補足',t.flow2||t.chain)+'<p>確かめること　'+esc(t.kpi)+'</p></div>';
    }
    if(parts.length)view+='<details class="staffNotes"><summary>制作メモ・社内試算（撮影用の要点とは別に表示）</summary>'+memo+'</details>';
    const old=eventsByPlan.get(t.id)||[];
    if (old.length) view+='<details><summary>変更履歴　'+old.length+'件</summary>'+old.map(e=>{
      const f=e.measurement;
      return '<div class="past0">'+dayText(e.at)+' 更新　'+(e.done?'収録済み':'未収録')+esc(filmingLabel(e))+(f?' ／ 実測 '+signed(measuredMinutes(f))+'・'+f.count+'件':'')+'</div>';
    }).join('')+'</details>';
    el('detail').innerHTML=view;
    el('detail').scrollTop=0;
    for (const h of root.querySelectorAll('[data-calc]')) calculation(h);
  }
  function syncSelection() {
    if (local && history.replaceState && location.hash.slice(1)!==focus) {
      history.replaceState(null,'','#'+focus);
    }
  }
  function paint(saved) {
    refreshInfo();
    const size=renderList();
    if (focus) return showPlan(activePlan());
    const detail=el('detail');
    if (!saved){
      detail.textContent=size?'一覧から台本を選ぶと、ここに収録状況と台本を表示します。':'';
      return;
    }
    const hint=size?'次の台本を一覧から選んでください。':'この絞り込みに該当する台本は残っていません。';
    detail.innerHTML='<p class="head">'+esc(saved.id)+'　'+status(saved)+'で保存</p>'+
      '<h2>'+esc(saved.title)+'</h2><p>'+hint+'</p>';
    detail.scrollTop=0;
  }
  function filterChanged() {
    focus=''; limit=35;el('list').scrollTop=0;paint();
    if (local && location.hash) syncSelection();
  }
  function fromBackup(value) {
    const pack=Array.isArray(value)?{rows:value,history:[]}:value;
    if (!pack || !Array.isArray(pack.history) || !validBackup(pack)) throw Error('企画と履歴の形式・番号・撮影日をご確認ください。');
    return pack;
  }
  function disable(lock) {
    pending=lock;
    root.querySelectorAll('button,select,input').forEach(b=>{b.disabled=lock});
  }
  async function update(t,done,measurement,recordedOn=state(t).recordedOn??null) {
    const previous=state(t).previous;
    const delta={operation:'save',id:t.id,previous,done,measurement,recordedOn:done?recordedOn:null};
    msg('保存しています…');
    if(local){
      const data=fromLocal();
      if((data.history.find(e=>e.id===t.id)?.previous||'')!==previous)throw Error('別のタブで変更されています。開き直してください。');
      data.history.unshift({...delta,previous:crypto.randomUUID(),at:new Date().toISOString()});
      setData(data,true);
    }else{
      const data=await remote(delta);
      const event=data.history.find(e=>e?.id===t.id);
      if (!event?.previous || event.previous===previous || event.done!==done ||
          (event.recordedOn??null)!==delta.recordedOn || !data.rows.some(r=>r.id===t.id)) {
        throw Error('台本の保存結果が一致しません。');
      }
      setData(data);
    }
    msg(t.id+' の1本を'+status(t)+'として保存しました。');
    paint(t);
    syncSelection();
    (el('list').querySelector('.chosen')||el('status')).scrollIntoView({block:'nearest'});
  }
  async function runAction(job) {
    if (pending)return;
    disable(true);
    try{await job()}catch(error){
      msg('保存を確認できません。'+error.message+' 最新の状態を読み直してください。');
      el('status').scrollIntoView({block:'nearest'});
      if (el('shot')){
        el('shot').checked=state(activePlan()).done;
        el('shot').indeterminate=false;
      }
      if (el('filmed'))el('filmed').value=state(activePlan()).recordedOn||'';
    }finally{disable(false)}
  }
  async function init() {
    if (!el('status'))root.innerHTML='<div class="top"><div><h2>収録する台本を選ぶ</h2><p class="note">'+(local?'チェックと撮影日をこのブラウザに保存。端末を変える前に記録を書き出してください。':'管理者用のデータベースに自動保存。')+'</p></div><div class="row"><button id="yt-refresh">再読込</button><button id="yt-export">記録を書き出す</button><button id="yt-import">データを読み込む</button><input hidden type="file" id="yt-importfile" accept=".json"></div></div>'+
      '<p class="note" id="yt-status" role="status" aria-live="polite"></p><div class="panbox"><div class="yt-controls"><div class="row"><button data-tab="todo">未収録</button><button data-tab="done">収録済み</button><button data-tab="all">すべて</button></div><span class="note" id="yt-sums"></span></div>'+
      '<div class="pan" id="yt-filters"></div><div class="yt-controls"><span class="green" aria-live="polite" id="yt-size"></span><div class="row"><button id="yt-daily">全社のAI導入企画</button><button id="yt-staff">人員調整</button><button id="yt-clear">絞り込みを解除</button></div></div></div>'+
      '<div class="split" id="yt-split"><div class="trace" id="yt-list"></div><div class="sheet" id="yt-detail"></div></div>';
    msg('');
    try{setData(local?fromLocal():await remote())}
    catch{msg('保存先を読み込めません。再読込してください。');return}
    if (!collection.length)msg('「データを読み込む」で、非公開の企画ファイルを登録できます。');
    else if(!local)msg('');
    if(local || /^#HY[0-9]{2}$/.test(location.hash)) {
      const target=collection.find(t=>t.id===location.hash.slice(1));
      if(target){
        resetFilters({state:state(target).done?'done':'todo',kw:!local?'兵庫7市':''});
        focus=target.id;
        el('split').classList.add('open');
      }
    }
    setup();paint();
    if (location.hash)el('list').querySelector('.chosen')?.scrollIntoView({block:'nearest'});
  }
  root.addEventListener('input',e=>{
    const f=e.target.dataset.filter;
    if(f){filters[f]=e.target.value;msg('');filterChanged()}
    if(e.target.form?.dataset.calc)calculation(e.target.form);
  });
  root.addEventListener('reset',e=>{if(e.target.dataset.calc)queueMicrotask(()=>calculation(e.target))});
  root.addEventListener('change',e=>{
    const a=e.target;
    if(a.id==='yt-shot') {
      const t=activePlan();
      const val=a.checked;
      if(!val&&!confirm('「'+t.title+'」を未収録に戻しますか？')){a.checked=true;return}
      // サーバーの保存結果を確認するまでチェックを確定しない。
      a.indeterminate=true;
      runAction(()=>update(t,val,state(t).measurement,val?today():null));
    }
    if(a.id==='yt-importfile' && a.files[0]){
      const file=a.files[0];a.value='';
      runAction(async()=>{
        const pack=fromBackup(JSON.parse(await file.text()));
        if(!confirm(pack.rows.length+'本の企画を読み込みます。保存済みのチェックと実測は優先して残します。'))return;
        if(local){
          const current=fromLocal();
          const keys=new Set(current.history.map(o=>o.id));
          const printable=new Set(current.rows.map(o=>o.id));
          const more=pack.history.filter(x=>printable.has(x.id)&&!keys.has(x.id));
          setData({rows:current.rows,history:[...current.history,...more]},true);
        }else{
          setData(await remote({operation:'import',rows:pack.rows,history:pack.history}));
        }
        setup();filterChanged();msg('読込みが完了しました。');
      })
    }
  });
  root.addEventListener('submit',e=>{
    e.preventDefault();
    if (e.target.id==='yt-date'){
      // キー入力の途中でも change が発火するので、明示的に確定した日付だけ保存する。
      const t=activePlan(),day=el('filmed').value||null;
      if(day!==(state(t).recordedOn??null))runAction(()=>update(t,true,state(t).measurement,day));
      return;
    }
    if (e.target.dataset.calc==='fact'){
      const a=calculation(e.target);
      const u=activePlan();
      runAction(()=>update(u,state(u).done,a));
    }
  });
  root.addEventListener('click',e=>{
    const btn=e.target.closest('button');
    if(!btn||pending)return;
    const input=btn.dataset;
    if(input.enterprise){
      const jumpTo=collection.find(t=>t.id===input.enterprise);
      if(!jumpTo){msg('新しい企画集を読み込んでください。');return}
      resetFilters({state:'all'});focus=jumpTo.id;setup();paint();uiFocus();return;
    }
    if(input.pick){
      el('detail').scrollTop=0;
      focus=input.pick;
      uiFocus();
    }
    if(input.tab){
      filters.state=input.tab;
      setup();msg('');filterChanged();
    }
    if(btn.id==='yt-refresh')runAction(init);
    if(btn.id==='yt-more'){const top=el('list').scrollTop;limit+=35;renderList();el('list').scrollTop=top}
    if(btn.id==='yt-back'){el('split').classList.remove('open');el('list').querySelector('.chosen')?.scrollIntoView({block:'nearest'})}
    if(btn.id==='yt-export')saveCopy('YouTube-収録記録.json',{rows:collection,history:log});
    if(btn.id==='yt-import')el('importfile').click();
    if(['yt-daily','yt-staff','yt-clear'].includes(btn.id)){
      resetFilters();
      if(btn.id==='yt-daily'){
        const whole=collection.find(t=>t.details);
        if(whole){
          filters.state='todo';filters.scope=whole.scope;
          msg('部署をまたいでAIを使う企画を表示しています。');
          setup();filterChanged();return;
        }
        const selected=collection.find(t=>t.pair&&t.reserveOK);
        if(selected){filters.score=selected.score;filters.margin=selected.margin}
        else filters.score='日常の候補';
      }
      if(btn.id==='yt-staff'){
        filters.kw='シフト';
      }
      msg('');setup();filterChanged();
    }
  });
  function uiFocus() {
    el('split').classList.add('open');
    el('list').querySelectorAll('.entry').forEach(b=>b.classList.toggle('chosen',b.dataset.pick===focus));
    showPlan(activePlan());
    syncSelection();
    if(matchMedia('(max-width:830px)').matches)el('detail').scrollIntoView({block:'start'});
  }
  if (local) window.addEventListener('hashchange',()=>runAction(init));
  init().catch(()=>msg('企画を読み込めません。ファイル形式と保存設定をご確認ください。'));
})();`;

export const studioCss = String.raw`#studioYt{color:var(--ink,#192d36);font:15px/1.68 system-ui,"Hiragino Sans","Yu Gothic",sans-serif;min-width:0;overflow-wrap:anywhere;--yt:var(--accent,#1d6055);--yt-dark:var(--accent-hover,#12443b);--mut:var(--muted,#4c5f5b);--edge:var(--border,#d5e3de);--soft:var(--alt,#edf7f3)}
#studioYt *{box-sizing:border-box;letter-spacing:normal}
#studioYt [hidden]{display:none!important}
#studioYt :where(p,h2,h3,h4){margin:0 0 .55rem;line-height:1.55}#studioYt h2{font-size:22px}#studioYt p{font-size:15px}#studioYt h3{font-size:17px}
#studioYt :is(input,select,button){font:inherit;color:inherit;min-height:39px;border-radius:8px;border:1px solid var(--edge);background:white;min-width:0;text-align:left;padding:7px 11px;cursor:pointer}
#studioYt :is(button:hover,.chosen){background:var(--soft);border-color:var(--yt);color:var(--yt-dark)}
#studioYt .call{background:var(--yt);color:white;border-color:var(--yt);font-weight:700}
#studioYt .call:hover{background:var(--yt-dark);color:white}
#studioYt [disabled]{opacity:.55}
#studioYt :focus-visible{outline:3px solid #d18b2f;outline-offset:3px}
#studioYt a{color:var(--yt)}
#studioYt .top,#studioYt .yt-controls{display:flex;gap:8px 12px;align-items:center;flex-wrap:wrap;justify-content:space-between}
#studioYt .row{display:flex;flex-wrap:wrap;gap:7px;align-items:center}
#studioYt .top{margin-block:6px 13px}
#studioYt .yt-controls{position:static;height:auto;width:auto}
#studioYt [data-tab][aria-pressed="true"]{background:var(--yt);color:white;border-color:var(--yt);font-weight:700}
#studioYt .moreFilters{grid-column:1/-1;border:0;padding:0;margin:3px 0}
#studioYt .moreFilters summary{color:var(--yt);width:fit-content;font-size:14px;cursor:pointer}
#studioYt .moreFilters .pan{margin-top:10px;padding:0}
#studioYt .workflow{background:var(--soft);border:1px solid var(--edge);border-radius:10px;padding:15px;margin:14px 0}
#studioYt .workflow h3{font-size:14px;color:var(--yt);margin:0 0 5px}
#studioYt .workflow h3:not(:first-child){margin-top:14px}
#studioYt .workflow p{font-size:16px;font-weight:650;margin:0}
#studioYt .workflow ol{margin:0}
#studioYt .yt-guide{margin-top:14px}
#studioYt .yt-guide ol{display:grid;list-style:none;padding:0;border:1px solid var(--edge);background:white;border-radius:8px;overflow:hidden}
#studioYt .yt-guide li{display:grid;grid-template-columns:9em minmax(0,1fr);align-items:baseline;gap:2px 12px;padding:9px 12px}
#studioYt .yt-guide li+li{border-top:1px solid var(--edge)}
#studioYt .yt-guide li strong{color:var(--yt);font-size:14px}
#studioYt .yt-guide li:first-child{background:var(--soft);font-weight:650}
#studioYt .yt-guide li:last-child{background:#fff6e5}
#studioYt .yt-guide li:last-child strong{color:#805009}
@media(max-width:1100px){#studioYt .yt-guide li{grid-template-columns:minmax(0,1fr)}}
#studioYt .systems{display:flex;flex-wrap:wrap;gap:6px 0;align-items:center;list-style:none;padding:0}
#studioYt .systems li{display:flex;align-items:center;max-width:100%;font-size:14px}
#studioYt .systems li::after{content:"→";padding:0 7px;color:var(--yt)}
#studioYt .systems li:last-child::after{content:none}
#studioYt .process{padding-left:1.55em;display:grid;gap:6px}
#studioYt .process li::marker{font-weight:700;color:var(--yt)}
#studioYt .workflow details{padding:9px 12px;background:white;margin:12px 0 0;font-size:14px}
#studioYt .workflow details ol{margin-top:8px}
#studioYt .note,#studioYt small{color:var(--mut);font-size:.875rem}
#studioYt #yt-sums{font-weight:600}
#studioYt #yt-filters{margin-top:14px}
#studioYt fieldset{margin:12px 0;padding:12px;border:1px solid var(--edge);border-radius:8px;min-width:0}#studioYt legend{font-weight:700}#studioYt .pan{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px;padding-bottom:15px;margin:0}
#studioYt .pan label,#studioYt .nums label{display:grid;gap:4px;color:var(--mut);font-size:.875rem;font-weight:600}
#studioYt :is(input,select){width:100%;font-size:15px;color:var(--ink,#192d36);font-weight:400}
#studioYt .moreFilters .pan{grid-template-columns:repeat(3,minmax(0,1fr))}
#studioYt .split{display:grid;grid-template-columns:minmax(255px,39%) minmax(0,1fr);gap:15px;align-items:start;margin-top:12px}
#studioYt .trace{overflow:auto;max-height:74vh;padding:0 6px 0 0}
#studioYt .entry{display:block;margin:0 0 7px;width:100%;padding:12px;line-height:1.45}
#studioYt .entry b{display:block;margin:5px 0 6px;line-height:1.52}
#studioYt .itemHead{display:flex;align-items:center;flex-wrap:wrap;gap:4px 10px}
#studioYt .flag{display:inline-block;font-size:.875rem;font-weight:700;line-height:1.6;padding:2px 8px;border-radius:5px;background:var(--soft);color:var(--yt-dark)}
#studioYt .entry.recorded{background:#f0f2f4;border-color:#c7cfd6;color:#384956}
#studioYt .recorded .flag{background:#dce1e6;color:#263a48}
#studioYt .entry.chosen{box-shadow:inset 4px 0 var(--yt);border-color:var(--yt)}
#studioYt .entry:hover{border-color:var(--yt)}
#studioYt .entry small{display:block}
#studioYt .sheet,#studioYt .panbox{background:white;border:1px solid var(--block-line,var(--edge));padding:18px;border-radius:16px;margin:0;box-shadow:var(--shadow-rest,none)}
#studioYt .sheet{max-height:74vh;overflow:auto;scrollbar-gutter:stable}
#studioYt .tick{display:flex;padding:11px 14px;align-items:center;gap:9px;background:#e6eaee;border:1px solid #b6c4ce;border-radius:9px;font-weight:700;cursor:pointer}
#studioYt .tick:not(:has(:checked)){background:#fff;border-color:var(--edge)}
#studioYt .tick input{height:21px;width:21px;accent-color:var(--yt);margin:0;min-height:0;cursor:pointer}
#studioYt .sheet>div+div{margin-top:12px}
#studioYt .tip{border-left:4px solid #ce8823;background:#fff6dd;padding:12px 16px;border-radius:4px;font-size:14px;margin:8px 0}
#studioYt .who{margin-top:4px}
#studioYt .nums{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
#studioYt .timebox{background:var(--soft);padding:12px;border-radius:8px;border:1px solid var(--edge);margin-top:15px}
#studioYt .green{color:var(--yt);font-weight:700}
#studioYt .qr{padding:13px 0;border-top:1px solid var(--edge)}
#studioYt .qr p{white-space:pre-wrap}
#studioYt .past0{padding:10px 0;border-bottom:1px solid var(--edge)}
#studioYt .backBtn{display:none}
#studioYt .textarr{padding-left:1.2em;margin:5px 0 16px}
#studioYt .textarr li{padding:2px 0}
#studioYt .boxline{font-size:16px;line-height:1.7;font-weight:700}
#studioYt details{margin-block:12px;border:1px solid var(--edge);padding:12px;border-radius:8px}
#studioYt summary{font-weight:700;cursor:pointer}
#studioYt output{display:block;font-size:17px;line-height:1.4;font-weight:700;color:var(--yt);margin:12px 0}
#studioYt .links{padding:10px 0;display:flex;gap:5px;flex-wrap:wrap}
#studioYt .note:empty{display:none}
@media(max-width:830px){
 #studioYt .pan{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
 #studioYt .moreFilters .pan{grid-template-columns:repeat(2,minmax(0,1fr))}
 #studioYt .top .row{display:grid;grid-template-columns:auto 1fr 1fr;width:100%}
 #studioYt .top button{text-align:center;padding:7px 5px;font-size:.875rem}
 #studioYt .yt-controls{flex-direction:column}
 #studioYt .yt-controls .row{display:grid;grid-template-columns:repeat(3,minmax(0,1fr))}
 #studioYt .yt-controls button{text-align:center;font-size:14px;padding:6px 4px}
 #studioYt .systems{display:block}
 #studioYt .systems li{display:block}
 #studioYt .systems li::after{display:block;content:"↓";padding:0;line-height:1.3}
 #studioYt .nums{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
 #studioYt .split{display:block}#studioYt .trace,#studioYt .sheet{max-height:none;overflow:visible;padding-right:0}
 #studioYt .sheet{padding:13px}#studioYt .backBtn{display:block}
 #studioYt .split.open .trace,#studioYt .split:not(.open) .sheet{display:none}
 #studioYt .panbox{padding:12px}#studioYt .tick{width:100%}
 #studioYt :is(input,select){font-size:16px}
 #studioYt .entry{padding:10px}#studioYt .yt-controls{align-items:stretch}
}

#studioYt #yt-outline{padding:0;border:0}
#studioYt #yt-outline h3{font-size:14px;color:var(--mut);margin:18px 0 4px}
#studioYt .cue{padding:18px 0;border-top:1px solid var(--edge)}
#studioYt .cue h4{font-size:18px;font-weight:750;line-height:1.5;margin:0 0 5px;color:var(--yt);text-wrap:pretty}
#studioYt .cue .textarr{padding-left:1.32em;margin:0;font-size:17px;line-height:1.7}
#studioYt .cue li::marker{color:var(--yt)}
#studioYt .cue:nth-of-type(4),#studioYt .cue:nth-of-type(10){padding:14px;border-left:4px solid var(--yt);border-top:none;background:var(--soft);color:var(--yt-dark)}
#studioYt .cue:nth-of-type(10) li{font-weight:700}
#studioYt .cue li{padding:2px 0}
#studioYt .staffNotes{margin-top:18px}
@media print{#studioYt .staffNotes{display:none}#studioYt .cue{break-inside:avoid}}
@media print{#studioYt .panbox,#studioYt .trace,#studioYt .tools,#studioYt .backBtn,#studioYt .top{display:none}
#studioYt .split,#studioYt .split:not(.open) .sheet{display:block;max-height:none;overflow:visible}}
`;
