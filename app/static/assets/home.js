import {$, el, api} from '/assets/common.js';
import {initAuth} from '/assets/auth.js';
const COLORS = ['#ffd43b', '#ffab91', '#a5d8ff', '#b2f2bb', '#d0bfff', '#ffc9de'];
const SLOTS = [[1,1,2],[2,2,2],[3,3,2],[4,1,2],[5,2,2],[1,4,2],[2,5,2],[4,4,2],[3,6,2],[5,5,2],[3,1,1]]; // 요일, 시작, 길이
let session = localStorage.getItem('session'); if (!session) localStorage.setItem('session', session = crypto.randomUUID());
let chatOn = true, slugs = {}, all = [], symptoms = {}, school = null, rules = [], loading = Promise.resolve(), current = '';
const key = s => s.toLowerCase().replace(/\s|국립/g, '').replace('대학교', '대');
const count = s => Object.values(s.rules).reduce((a, b) => a + b, 0);

function drawSchools() {
  const k = key($('filter').value), hit = all.filter(s => !k || [s.name, s.city, ...s.aliases].some(n => key(n).includes(k)));
  $('total').textContent = `${hit.length}곳`;
  const group = (title, list) => list.length ? [el('h3', {textContent: title}), el('ul', {}, ...list.map(s => el('li', {}, el('button', {className: count(s) ? 'on' : '', onclick: () => { location.hash = s.id; }}, s.name, el('small', {textContent: s.city})))))] : [];
  $('schools').replaceChildren(...group('규정을 확인한 학교', hit.filter(count)), ...group('아직 홈페이지만 안내하는 학교', hit.filter(s => !count(s))));
  if (!hit.length) $('schools').append(el('p', {className: 'note', textContent: '목록에 없는 학교입니다. 대구·경북 지역 4년제 대학만 안내합니다.'}));
}
$('filter').oninput = drawSchools;
$('filter').onkeydown = e => { if (e.key === 'Enter') $('schools').querySelector('button')?.click(); };

function drawGrid() {
  const g = $('grid'), off = matchMedia('(min-width:641px)').matches ? 1 : 0;
  g.replaceChildren(el('b', {className: 'corner'}), ...['월', '화', '수', '목', '금'].map(d => el('b', {textContent: d})));
  for (let r = 0; r < 7; r++) {
    const h = el('b', {className: 'h', textContent: 9 + r}); h.style.gridArea = `${r + 2} / 1`; g.append(h);
    for (let c = 1; c <= 5; c++) { const i = el('i'); i.style.gridArea = `${r + 2} / ${c + off}`; g.append(i); }
  }
  Object.keys(symptoms).forEach((name, n) => {
    const [d, s, len] = SLOTS[n], has = school.rules[name];
    const b = el('button', {className: 'slot' + (has ? '' : ' none'), title: symptoms[name], onclick: () => pick(name)}, name, len > 1 ? el('small', {textContent: has ? '해결 방법' : '학교 확인'}) : null);
    b.dataset.s = name; b.setAttribute('aria-pressed', name === current); b.style.gridArea = `${s + 1} / ${d + off} / span ${len}`; b.style.setProperty('--c', COLORS[n % COLORS.length]); g.append(b);
  });
}
matchMedia('(min-width:641px)').onchange = () => { if (school) drawGrid(); };

const parse = d => { const [y, m, day] = d.split('-').map(Number); return Date.UTC(y, m - 1, day) / 864e5; };
const md = d => { const [, m, day] = d.split('-').map(Number); return `${m}월 ${day}일(${'일월화수목금토'[new Date(d + 'T00:00:00Z').getUTCDay()]})`; };
function drawDue() {
  const now = parse(new Date().toLocaleDateString('sv-SE', {timeZone: 'Asia/Seoul'})), left = school.schedule.filter(e => parse(e.end) >= now);
  const link = (href, text) => el('a', {href, target: '_blank', rel: 'noopener', textContent: text});
  const range = e => e.start === e.end ? md(e.start) : `${md(e.start)} ~ ${md(e.end)}`, name = e => e.kind + (e.target ? ` (${e.target})` : '');
  if (!left.length) {
    const past = school.past;
    $('due').replaceChildren(past.length ? el('div', {className: 'past'}, el('b', {textContent: '새 학기 일정은 아직 확인 전입니다'}), el('p', {textContent: `아래는 지난 ${past[0].basis} 일정입니다. 올해 날짜가 아니니 시기만 참고하세요.`}),
      el('ul', {}, ...past.map(p => el('li', {textContent: `${name(p)} ${p.start.slice(0, 4)}년 ${range(p)}`}))), link(past[0].source, '지난 공지 원문'), ' · ', link(school.url, '학교 공지 확인')) : el('p', {className: 'plan'}, '다음 수강신청 일정은 아직 확인하지 못했습니다. ', link(school.url, '학교 공지 보기')));
    return;
  }
  const [e, ...rest] = left, d = parse(e.start) - now;
  $('due').replaceChildren(el('div', {className: 'due'}, el('strong', {textContent: d > 0 ? `D-${d}` : d === 0 ? 'D-DAY' : '진행 중'}), el('b', {textContent: name(e)}), el('span', {textContent: range(e)})),
    el('p', {className: 'plan'}, ...rest.flatMap(r => [`${name(r)} ${range(r)}`, el('br')]), `${e.basis}. 바뀔 수 있습니다. `, link(e.source, '원문 보기')),
    el('div', {className: 'cal'}, el('a', {href: `/api/schools/${school.id}/calendar.ics`, textContent: '휴대폰 캘린더에 모두 추가'}), link(google(e), '구글 캘린더에 추가')));
}
function google(e) {
  const next = new Date(Date.parse(e.end + 'T00:00:00Z') + 864e5).toISOString().slice(0, 10), day = s => s.replaceAll('-', '');
  return 'https://calendar.google.com/calendar/render?' + new URLSearchParams({action: 'TEMPLATE', text: `${school.name} ${e.kind}${e.target ? ` (${e.target})` : ''}`, dates: `${day(e.start)}/${day(next)}`, details: `시작 시각과 변경 여부를 학사공지에서 꼭 확인하세요.\n${e.source}`});
}
let plan = null;
async function drawTools() {
  const at = school; let t; $('prep').hidden = true; try { t = await api(`/api/schools/${at.id}/tools`); } catch { return; } if (school !== at) return;
  plan = t.credits; $('cResult').replaceChildren(); $('credits').reset(); $('credits').hidden = !plan;
  $('cNote').replaceChildren(...(plan ? [plan.note ? plan.note + ' ' : '', el('a', {href: plan.source, target: '_blank', rel: 'noopener', textContent: '공식 기준 보기'})] : ['이 학교의 최대 신청학점은 공식 안내에서 아직 확인하지 못했습니다. ', el('a', {href: at.url, target: '_blank', rel: 'noopener', textContent: '학교 홈페이지'})]));
  if (plan) $('cGroup').replaceChildren(...plan.groups.map((g, i) => el('option', {value: i, textContent: g.name})));
  drawChecks(t.checklist); $('prep').hidden = false;
}
$('credits').onsubmit = async e => {
  e.preventDefault(); const num = id => $(id).value === '' ? null : Number($(id).value), at = school;
  try {
    const r = await api('/api/credits', {school: at.id, group: Number($('cGroup').value), gpa: num('cGpa'), earned: num('cEarned'), failed: $('cF').checked, warned: $('cWarn').checked}); if (school !== at) return;
    $('cResult').replaceChildren(el('strong', {textContent: r.max === null ? '제한 없음' : `최대 ${r.max}학점`}), ...r.why.map(w => el('p', {textContent: w})));
  } catch (x) { $('cResult').replaceChildren(el('p', {textContent: x.message})); }
};
$('credits').oninput = () => $('cResult').replaceChildren(); // 입력을 바꾸면 이전 결과를 지운다
function drawChecks(items) {
  // 다음 학기 일정이 들어오면 새 목록으로 시작한다
  const key = `check:${school.id}:${school.schedule.at(-1)?.start || ''}`; let saved = []; try { saved = JSON.parse(localStorage.getItem(key)) || []; } catch {}
  const count = () => { $('done').textContent = `${items.filter(i => saved.includes(i.text)).length} / ${items.length}`; };
  $('checks').replaceChildren(...['전날', '당일', '끝난 뒤'].flatMap(when => { const list = items.filter(i => i.when === when); return list.length ? [el('h3', {textContent: when}), ...list.map(i => {
    const box = el('input', {type: 'checkbox', checked: saved.includes(i.text)}); box.onchange = () => { saved = box.checked ? [...saved, i.text] : saved.filter(s => s !== i.text); localStorage.setItem(key, JSON.stringify(saved)); count(); };
    return el('label', {className: 'tick'}, box, el('span', {}, i.text, i.source ? el('a', {href: i.source, target: '_blank', rel: 'noopener', textContent: '근거'}) : null)); })] : []; }));
  count();
}
$('share').onclick = async () => {
  const url = `${location.origin}/s/${school.id}${current ? '/' + slugs[current] : ''}`, title = `${school.name} ${current ? symptoms[current] : '수강신청 안내'}`;
  if (navigator.share && matchMedia('(pointer:coarse)').matches) { try { await navigator.share({title, url}); } catch {} return; }
  try { await navigator.clipboard.writeText(`${title}\n${url}`); $('share').textContent = '복사했습니다'; } catch { prompt('이 주소를 복사하세요', url); }
};
function solved(r) {
  const key = `fb:${school.id}:${r.question}`, box = el('div', {className: 'solved'}), done = () => box.replaceChildren('의견을 남겨주셔서 감사합니다.');
  if (localStorage.getItem(key)) { done(); return box; }
  const vote = ok => async () => { try { await api('/api/feedback', {school: school.id, record_id: r.id, solved: ok}); localStorage.setItem(key, '1'); done(); } catch (x) { box.replaceChildren(x.message); } };
  box.append('해결됐나요?', el('button', {textContent: '해결됐어요', onclick: vote(true)}), el('button', {textContent: '아니요', onclick: vote(false)})); return box;
}
const source = r => el('div', {className: 'src'}, el('span', {textContent: r.answered_on}), el('a', {href: r.source, target: '_blank', rel: 'noopener', textContent: '공식 안내 보기'}));
function show(title, list, situation, empty) {
  $('title').textContent = title; $('result').hidden = false;
  $('answers').replaceChildren(...(list.length ? list.map(r => el('article', {}, el('span', {className: 'tag', textContent: r.category}), el('h3', {textContent: r.question}), el('p', {textContent: r.answer}), source(r), solved(r)))
    : [el('article', {}, el('p', {textContent: empty}), el('div', {className: 'src'}, el('a', {href: school.url, target: '_blank', rel: 'noopener', textContent: `${school.name} 홈페이지`})))]));
  $('draft').value = `안녕하세요. ${school.name} (학과, 학년)입니다.\n수강신청 중 해결되지 않는 문제가 있어 문의드립니다.\n\n막힌 상황: ${situation}\n과목명과 분반: \n시도한 시간: \n화면에 나온 문구: \n${list[0] ? `확인한 안내: ${list[0].source}\n` : ''}\n신청할 수 있는 방법과 기간을 알려주시면 감사하겠습니다.`;
  $('contact').textContent = school.contact; $('copy').textContent = '문의글 복사'; $('share').textContent = '링크 공유';
  $('result').scrollIntoView(); $('title').focus({preventScroll: true});
}
async function pick(name) {
  current = name; history.replaceState(null, '', `#${school.id}/${slugs[name]}`); for (const b of document.querySelectorAll('[data-s]')) b.setAttribute('aria-pressed', b.dataset.s === name);
  const at = school; let failed = false; try { await loading; } catch { failed = true; }
  if (school !== at || current !== name) return; // 기다리는 동안 다른 것을 눌렀다
  show(symptoms[name], rules.filter(r => r.category === name), symptoms[name], failed ? '규정을 불러오지 못했습니다. 새로고침한 뒤 다시 눌러 주세요.' : '이 항목은 학교 공식 안내에서 아직 확인하지 못했습니다. 추측으로 안내하지 않으니 학교에 직접 확인해 주세요.');
}
$('search').onsubmit = async e => {
  e.preventDefault(); const t = $('q').value.trim(); if (!t) return;
  let found = [], problem = ''; try { found = await api('/api/search', {school: school.id, query: t}); } catch (x) { problem = x.message; }
  current = ''; history.replaceState(null, '', `#${school.id}`); for (const b of document.querySelectorAll('[data-s]')) b.setAttribute('aria-pressed', false);
  show(`'${t}'와 가까운 안내`, found.slice(0, 3), t, problem || '이 상황에 맞는 규정을 찾지 못했습니다. 학교에 직접 확인해 주세요.');
};
$('copy').onclick = async () => { try { await navigator.clipboard.writeText($('draft').value); $('copy').textContent = '복사했습니다'; } catch { $('draft').select(); $('copy').textContent = '선택된 글을 복사하세요'; } };
$('change').onclick = () => { location.hash = ''; };

async function route() {
  const [id, slug] = location.hash.slice(1).split('/'); if (id === 'report') return;
  school = all.find(s => s.id === id) || null; current = '';
  $('pick').hidden = !!school; $('school').hidden = !school; $('result').hidden = true; $('fab').hidden = !chatOn || !school || !count(school);
  if (!school) { $('prep').hidden = true; document.title = $('site').textContent; $('filter').value = ''; drawSchools(); scrollTo(0, 0); return; }
  document.title = `${school.name} | ${$('site').textContent}`; $('schoolName').textContent = school.name;
  $('schoolInfo').textContent = count(school) ? `공식 안내에서 확인한 규정 ${count(school)}건으로 막힌 이유를 찾아드립니다.` : '이 학교의 규정은 아직 확인하지 못했습니다. 막힌 곳을 누르면 학교에 보낼 문의글을 만들어 드립니다.';
  $('home').href = school.url; $('applyUrl').href = school.apply_url; $('applyUrl').hidden = !school.apply_url; $('q').value = ''; $('search').hidden = !count(school);
  drawDue(); $('boardLink').href = `/board#${school.id}`; $('rSchool').value = school.id; $('chatTitle').textContent = `${school.name} 챗봇`;
  $('log').replaceChildren(el('div', {className: 'msg', textContent: '수강신청이 어디서 막혔는지 적어주세요. AI가 답하므로 틀릴 수 있으니 출처를 꼭 확인하세요. 이름, 학번, 전화번호는 적지 마세요.'}));
  rules = []; drawGrid(); scrollTo(0, 0); $('schoolName').focus({preventScroll: true});
  const mine = school; loading = api(`/api/schools/${mine.id}/rules`).then(r => { if (school === mine) rules = r; }); loading.catch(() => {}); drawTools();
  const name = Object.keys(slugs).find(k => slugs[k] === slug); if (name) pick(name);
}
addEventListener('hashchange', route);

const say = (cls, text) => { const m = el('div', {className: 'msg pre ' + cls, textContent: text}); $('log').append(m); m.scrollIntoView({block: 'end'}); return m; };
const cite = list => el('div', {className: 'note'}, ...[...new Map(list.map(r => [r.source, r])).values()].map(r => el('a', {href: r.source, target: '_blank', rel: 'noopener', textContent: `출처: ${r.answered_on}`})));
$('fab').onclick = () => { $('chat').showModal(); $('say').focus(); };
$('close').onclick = () => $('chat').close();
$('chat').onclick = e => { if (e.target === $('chat')) $('chat').close(); };
$('ask').onsubmit = async e => {
  e.preventDefault(); const text = $('say').value.trim(), send = $('ask').querySelector('button'), id = school.id; if (!text || send.disabled) return;
  $('say').value = ''; send.disabled = true; say('me', text); const m = say('', '규정을 찾고 있습니다…');
  try { const r = await api('/api/chat', {session_id: session, school: id, question: text}); m.textContent = r.answer; if (r.sources.length) m.append(el('details', {}, el('summary', {textContent: '근거가 된 규정 원문'}), ...r.sources.map(s => el('p', {textContent: `${s.question}\n${s.answer}`}))), cite(r.sources)); }
  catch (x) {
    const near = await api('/api/search', {school: id, query: text}).catch(() => []);
    m.textContent = near.length ? `${x.message} 대신 가까운 규정을 보여드립니다.` : `${x.message} 급하면 학교에 직접 확인해 주세요.`;
    for (const n of near.slice(0, 2)) say('', `${n.question}\n\n${n.answer}`).append(cite([n]));
  }
  send.disabled = false; $('log').scrollTop = $('log').scrollHeight; $('say').focus();
};

async function drawMine() {
  let rows; try { rows = await api('/api/inquiries', null, {'X-Session-Id': session}); } catch { return; }
  $('mine').replaceChildren(...rows.map(r => el('div', {}, el('strong', {textContent: `${r.number} ${r.school}`}), ` ${r.reply ? '답변 완료' : '확인 중'}`, el('p', {className: 'pre', textContent: r.question}), r.reply ? el('p', {className: 'pre', textContent: '답변: ' + r.reply}) : null)));
}
$('form').onsubmit = async e => {
  e.preventDefault(); const b = $('form').querySelector('.btn'); b.disabled = true;
  try { const r = await api('/api/inquiries', {session_id: session, school: $('rSchool').value, category: $('rCat').value, question: $('rBody').value.trim()}); $('rBody').value = ''; $('rMsg').className = ''; $('rMsg').textContent = `제보했습니다. 번호 ${r.number}`; drawMine(); }
  catch (x) { $('rMsg').className = 'err'; $('rMsg').textContent = x.message; }
  b.disabled = false;
};
try {
  const d = await api('/api/schools'); all = d.schools; symptoms = d.symptoms; slugs = d.slugs; chatOn = d.chat; $('ai').textContent = d.ai; $('site').textContent = d.name;
  for (const s of all) $('rSchool').append(el('option', {value: s.id, textContent: s.name}));
  const me = await initAuth(all, u => { location.hash = u.school; });
  if (me) $('boardLink').href = `/board#${me.school}`;
  if (me && !location.hash) location.replace(`#${me.school}`);
  await route();
} catch { $('total').textContent = '학교 목록을 불러오지 못했습니다. 새로고침해 주세요.'; }
drawMine(); setInterval(drawMine, 30000);
