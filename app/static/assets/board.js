import {$, el, api} from '/assets/common.js';
import {initAuth, openLogin, openVerify, user, verification} from '/assets/auth.js';
const view = $('view'), when = t => new Date(t.replace(' ', 'T') + 'Z').toLocaleString('ko-KR', {timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false});
let schools = [], school = null, turn = 0;
const fail = e => { view.replaceChildren(el('p', {className: 'empty', textContent: e.message})); };
const del = url => fetch(url, {method: 'DELETE'}).then(async r => { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || '지우지 못했습니다.'); });
const need = () => verification && user && !user.verified;
const canWrite = () => user?.school === school.id && !need();

async function report(kind, id) {
  if (!user) return openLogin(school.id);
  if (need()) return openVerify();
  const reason = prompt('신고 이유를 적어주세요. (예: 욕설, 강의 매매, 개인정보)'); if (reason === null) return;
  try { await api('/api/reports', {kind, id, reason: reason.trim().slice(0, 200)}); alert('신고했습니다.'); route(); } catch (e) { alert(e.message); }
}
function row(p) {
  return el('button', {onclick: () => { location.hash = `${school.id}/${p.id}`; }}, el('span', {className: 'tag', textContent: p.category}),
    el('strong', {}, p.title, ' ', p.comments ? el('b', {textContent: `[${p.comments}]`}) : null), el('small', {textContent: `${p.nickname}, ${when(p.created_at)}`}));
}
async function list() {
  const mine = ++turn, rows = await api(`/api/board/${school.id}`); if (mine !== turn) return;
  const box = el('div', {id: 'list'}, ...rows.map(row)), more = el('button', {id: 'more', className: 'btn line', textContent: '더 보기', hidden: rows.length < 20});
  let last = rows.at(-1)?.id;
  more.onclick = async () => { try { const next = await api(`/api/board/${school.id}?before=${last}`); box.append(...next.map(row)); last = next.at(-1)?.id; more.hidden = next.length < 20; } catch (e) { alert(e.message); } };
  if (!rows.length) box.append(el('p', {className: 'empty', textContent: '아직 글이 없습니다. 첫 질문을 남겨보세요.'}));
  const write = el('button', {className: 'btn', textContent: '글쓰기', onclick: () => { if (canWrite()) location.hash = `${school.id}/new`; else if (!user) openLogin(school.id); else if (user.school === school.id) openVerify(); else alert('가입한 학교의 게시판에만 글을 쓸 수 있습니다.'); }});
  view.replaceChildren(el('div', {className: 'bar'}, el('span', {className: 'note', textContent: '수강 자리를 사고파는 글은 올릴 수 없습니다.'}), write), box, more);
}
function editor() {
  if (!canWrite()) { location.hash = school.id; return; }
  const msg = el('p', {className: 'err', role: 'alert'}), send = el('button', {className: 'btn', textContent: '올리기'});
  const form = el('form', {}, el('label', {className: 'field'}, '분류', el('select', {id: 'wCat'}, ...['질문', '정보', '자유'].map(c => el('option', {textContent: c})))),
    el('label', {className: 'field'}, '제목', el('input', {id: 'wTitle', required: true, minLength: 2, maxLength: 80})),
    el('label', {className: 'field'}, '내용', el('textarea', {id: 'wBody', required: true, minLength: 5, maxLength: 5000, rows: 10})),
    el('p', {className: 'note', textContent: '이름, 학번, 전화번호는 적지 마세요. 글은 누구나 볼 수 있습니다.'}), msg, el('div', {className: 'act'}, send, el('button', {type: 'button', textContent: '취소', onclick: () => { location.hash = school.id; }})));
  form.onsubmit = async e => { e.preventDefault(); send.disabled = true; try { const r = await api('/api/posts', {category: $('wCat').value, title: $('wTitle').value, body: $('wBody').value}); location.hash = `${school.id}/${r.id}`; } catch (x) { msg.textContent = x.message; send.disabled = false; } };
  view.replaceChildren(form); $('wTitle').focus();
}
async function read(id) {
  const mine = ++turn, p = await api(`/api/posts/${id}`); if (mine !== turn) return;
  const tools = (kind, x, after) => x.mine ? el('button', {textContent: '지우기', onclick: async () => { if (confirm('지울까요?')) try { await del(`/api/${kind}s/${x.id}`); after(); } catch (e) { alert(e.message); } }}) : el('button', {textContent: '신고', onclick: () => report(kind, x.id)});
  const cs = el('div', {id: 'cs'}, el('strong', {textContent: `댓글 ${p.comments.length}`}), ...p.comments.map(c => el('div', {className: 'c'}, el('div', {}, el('small', {className: 'note', textContent: `${c.nickname}, ${when(c.created_at)}`}), tools('comment', c, route)), el('p', {className: 'pre', textContent: c.body}))));
  const area = el('textarea', {required: true, maxLength: 1000, placeholder: '댓글을 적어주세요', 'aria-label': '댓글'}), msg = el('p', {className: 'err', role: 'alert'}), form = el('form', {id: 'cform'}, area, msg, el('button', {className: 'btn', textContent: '댓글 쓰기'}));
  form.onsubmit = async e => { e.preventDefault(); const b = form.querySelector('.btn'); b.disabled = true; try { await api(`/api/posts/${id}/comments`, {body: area.value}); route(); } catch (x) { msg.textContent = x.message; b.disabled = false; } };
  view.replaceChildren(el('article', {}, el('div', {className: 'bar'}, el('button', {className: 'btn line', textContent: '목록', onclick: () => { location.hash = school.id; }}), el('div', {className: 'act'}, tools('post', p, () => { location.hash = school.id; }))),
    el('span', {className: 'tag', textContent: p.category}), el('h2', {textContent: p.title}), el('span', {className: 'note', textContent: `${p.nickname}, ${when(p.created_at)}`}), el('p', {className: 'pre', textContent: p.body}), cs,
    canWrite() ? form : user?.school === school.id ? el('button', {className: 'btn', textContent: '학교 이메일 인증하고 댓글 쓰기', onclick: openVerify}) : user ? el('p', {className: 'note', textContent: '이 학교로 가입한 학생만 댓글을 쓸 수 있습니다.'}) : el('button', {className: 'btn', textContent: '로그인하고 댓글 쓰기', onclick: () => openLogin(school.id)})));
}
async function route() {
  const [id, part] = location.hash.slice(1).split('/');
  school = schools.find(s => s.id === id) || schools.find(s => s.id === user?.school) || schools[0];
  $('pick').value = school.id; $('title').textContent = `${school.name} 게시판`; document.title = `${school.name} 게시판`; $('guide').href = `/#${school.id}`;
  try { if (part === 'new') editor(); else if (/^\d+$/.test(part || '')) await read(part); else await list(); } catch (e) { fail(e); }
  scrollTo(0, 0);
}
$('pick').onchange = () => { location.hash = $('pick').value; };
addEventListener('hashchange', route);
try {
  const d = await api('/api/schools'); schools = d.schools; $('site').textContent = d.name;
  $('pick').append(...schools.map(s => el('option', {value: s.id, textContent: s.name})));
  await initAuth(schools, route); await route();
} catch (e) { fail(e); }
