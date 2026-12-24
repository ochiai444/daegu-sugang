import {$, el, api, day} from '/assets/common.js';
const n = x => Number(x).toLocaleString('ko-KR'), STATUS = {answered: '답변', needs_human: '학교 확인', out_of_scope: '범위 밖'};
let data, tab = 'wait';
function item(t) {
  const left = el('div', {}, el('div', {className: 'meta'}, el('span', {className: 'tag', textContent: t.category}), el('span', {className: 'note', textContent: `${t.school}, ${t.number}, ${day(t.created_at)}`})), el('p', {className: 'pre', textContent: t.question}),
    null);
  if (t.reply) return el('article', {}, left, el('div', {}, el('span', {className: 'tag done', textContent: '답변 완료'}), el('p', {className: 'pre', textContent: t.reply})));
  const area = el('textarea', {placeholder: '제보한 학생에게 보낼 답변', 'aria-label': `${t.number} 답변`, maxLength: 3000}), err = el('p', {className: 'err'}), send = el('button', {className: 'btn', textContent: '답변 보내기'});
  send.onclick = async () => {
    if (!area.value.trim()) return area.focus();
    send.disabled = true;
    try { await api(`/api/admin/inquiries/${t.id}/reply`, {reply: area.value.trim()}); await load(); }
    catch (e) { err.textContent = e.message; send.disabled = false; }
  };
  return el('article', {}, left, el('div', {}, area, el('div', {className: 'row'}, send), err));
}
function draw() {
  const wait = data.inquiries.filter(t => !t.reply), done = data.inquiries.filter(t => t.reply), list = tab === 'wait' ? wait : done;
  $('wait').textContent = `답변 대기 ${wait.length}`; $('done').textContent = `답변 완료 ${done.length}`;
  for (const id of ['wait', 'done']) $(id).setAttribute('aria-pressed', id === tab);
  $('items').replaceChildren(...(list.length ? list.map(item) : [el('p', {className: 'note', textContent: tab === 'wait' ? '답변을 기다리는 제보가 없습니다.' : '답변한 제보가 없습니다.'})]));
}
for (const id of ['wait', 'done']) $(id).onclick = () => { tab = id; draw(); };
async function act(url, body, button) { button.disabled = true; try { await api(url, body); await load(); } catch (e) { alert(e.message); button.disabled = false; } }
function reported(r) {
  const b = (label, action, ask) => el('button', {className: 'btn line', textContent: label, onclick: e => { if (!ask || confirm(ask)) act('/api/admin/moderate', {kind: r.kind, id: r.id, action}, e.target); }});
  return el('article', {}, el('div', {}, el('div', {className: 'meta'}, el('span', {className: 'tag ' + (r.hidden ? 'wait' : ''), textContent: r.hidden ? '숨김' : '공개 중'}), el('span', {className: 'note', textContent: `${r.kind === 'post' ? '글' : '댓글'}, ${r.nickname}${r.banned ? ' (정지됨)' : ''}, 신고 ${r.reports}건`})), el('p', {className: 'pre', textContent: r.text}), r.reasons ? el('p', {className: 'bot', textContent: '신고 이유: ' + r.reasons}) : null),
    el('div', {className: 'row'}, r.hidden ? b('문제없음, 다시 공개', 'restore') : b('숨기기', 'hide'), r.hidden ? null : b('문제없음', 'restore'), b('삭제', 'delete', '완전히 지울까요?'), r.banned ? null : b('작성자 정지', 'ban', '작성자가 더 이상 로그인할 수 없습니다. 정지할까요?')));
}
function changed(s) {
  return el('article', {className: 'diff'}, el('div', {}, el('strong', {textContent: s.school}), ' ', el('a', {href: s.url, target: '_blank', rel: 'noopener', textContent: '원문 보기'}), ...s.removed.map(x => el('p', {className: 'old', textContent: x})), ...s.added.map(x => el('p', {className: 'new', textContent: x}))),
    el('div', {}, el('p', {className: 'note', textContent: 'data 폴더의 규정이나 일정을 고친 뒤 확인 처리하세요.'}), el('div', {className: 'row'}, el('button', {className: 'btn', textContent: '확인했음', onclick: e => act('/api/admin/sources/accept', {url: s.url}, e.target)}))));
}
const none = text => el('p', {className: 'note', textContent: text});
async function load() {
  data = await api('/api/admin/summary'); const t = data.totals;
  $('mode').textContent = (data.mode === 'demo' ? '챗봇 데모 모드 (API 호출 없음)' : '챗봇 모델 ' + data.mode) + `, 하루 비용 한도 $${data.daily_budget}, 확인된 학교 규정 ${n(data.records)}건`;
  $('stats').replaceChildren(...[['회원 (인증)', `${n(data.users.n)} (${n(data.users.verified)})`], ['챗봇 질문', n(t.turns)], ['챗봇이 답변', t.turns ? Math.round(t.answered / t.turns * 100) + '%' : '없음'], ['입력 토큰', n(t.input_tokens)], ['그중 캐시 읽기', n(t.cache_read_tokens)], ['출력 토큰', n(t.output_tokens)],
    ['누적 비용', '$' + t.cost_usd.toFixed(4) + (t.unpriced ? ` (${t.unpriced}건 제외)` : '')], ['평균 응답시간', (t.latency_ms / 1000).toFixed(1) + '초']].map(([k, v]) => el('div', {}, el('dt', {textContent: k}), el('dd', {textContent: v}))));
  draw();
  $('reported').replaceChildren(...(data.reported.length ? data.reported.map(reported) : [none('신고된 글이 없습니다.')]));
  const by = s => data.sources.filter(x => x.state === s);
  $('watchInfo').textContent = data.sources.length ? `출처 ${data.sources.length}곳을 7일마다 확인합니다. 마지막 확인 ${day(data.sources.map(s => s.checked_at).sort().at(-1))}, 접속 실패 ${by('error').length}곳${by('error').length ? ': ' + by('error').map(s => s.school).join(', ') : ''}` : '아직 확인하지 않았습니다.';
  $('sources').replaceChildren(...(by('changed').length ? by('changed').map(changed) : [none('바뀐 출처가 없습니다.')]));
  $('feedback').replaceChildren(...data.feedback.map(f => el('tr', {}, ...[f.school, f.category, f.question].map(v => el('td', {textContent: v})), ...[f.solved, f.unsolved].map(v => el('td', {className: 'num', textContent: v})))));
  $('turns').replaceChildren(...data.turns.map(x => el('tr', {}, ...[x.school, x.question, x.answer, STATUS[x.status]].map(v => el('td', {textContent: v})),
    ...[n(x.input_tokens + x.cache_write_tokens), n(x.cache_read_tokens), n(x.output_tokens), x.cost_usd == null ? '단가 없음' : '$' + x.cost_usd.toFixed(5)].map(v => el('td', {className: 'num', textContent: v})))));
}
load().catch(e => { $('mode').textContent = e.message; });
