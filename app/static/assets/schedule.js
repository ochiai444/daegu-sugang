import {$, el, api} from '/assets/common.js';
import {initAuth} from '/assets/auth.js';
const DAY = 864e5, at = d => Date.parse(d + 'T00:00:00Z') / DAY;
const md = d => { const [, m, day] = d.split('-').map(Number); return `${m}.${day}(${'일월화수목금토'[new Date(d + 'T00:00:00Z').getUTCDay()]})`; };
const range = e => e.start === e.end ? md(e.start) : `${md(e.start)}~${md(e.end)}`, name = e => e.kind + (e.target ? ` (${e.target})` : '');
const kind = k => /꾸러미|장바구니|선수강/.test(k) ? 'pre' : /정정|변경|확인/.test(k) ? 'fix' : '';
const now = at(new Date().toLocaleDateString('sv-SE', {timeZone: 'Asia/Seoul'}));

function draw(schools) {
  const next = schools.map(s => ({...s, left: s.schedule.filter(e => at(e.end) >= now)})).filter(s => s.left.length).sort((a, b) => at(a.left[0].start) - at(b.left[0].start));
  const all = next.flatMap(s => s.left), from = Math.min(now, ...all.map(e => at(e.start))) - 1, to = Math.max(...all.map(e => at(e.end))) + 2, pos = d => (d - from) / (to - from) * 100;
  if (!next.length) $('next').append(el('p', {className: 'note', textContent: '확인된 다음 일정이 없습니다.'}));
  else for (let d = new Date(from * DAY), first = true; d.getTime() / DAY < to; d = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1)), first = false) {
    const left = pos(d.getTime() / DAY), after = pos(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1) / DAY); if (first && after - left < 12) continue; // 좁은 첫 달은 글자가 겹친다
    const s = el('span', {textContent: `${d.getUTCMonth() + 1}월`}); s.style.left = left + '%'; $('axis').append(s);
  }
  $('next').append(...next.map(s => {
    const d = at(s.left[0].start) - now, track = el('div', {className: 'track'});
    for (const e of s.left) { const b = el('i', {className: kind(e.kind), title: `${name(e)} ${range(e)}`}); b.style.left = pos(at(e.start)) + '%'; b.style.width = pos(at(e.end) + 1) - pos(at(e.start)) + '%'; track.append(b); }
    const today = el('u'); today.style.left = pos(now) + '%'; track.append(today);
    return el('a', {className: 'row', href: `/#${s.id}`}, el('div', {}, el('strong', {}, s.name, el('b', {textContent: d > 0 ? `D-${d}` : d === 0 ? 'D-DAY' : '진행 중'})), ...s.left.map(e => el('small', {textContent: `${name(e)} ${range(e)}`}))), track);
  }));
  const wait = schools.filter(s => !next.some(n => n.id === s.id));
  $('pastBox').hidden = !wait.length;
  $('past').append(...wait.map(s => el('a', {className: 'row', href: `/#${s.id}`}, el('strong', {textContent: s.name}), el('div', {}, ...(s.past.length ? [el('small', {textContent: `지난 ${s.past[0].basis}`}), ...s.past.map(e => el('small', {textContent: `${name(e)} ${e.start.slice(0, 4)}년 ${range(e)}`}))] : [el('small', {textContent: '공개된 일정을 찾지 못했습니다. 학교 공지를 확인하세요.'})])))));
}
$('share').onclick = async () => {
  const url = location.origin + '/schedule';
  if (navigator.share && matchMedia('(pointer:coarse)').matches) { try { await navigator.share({title: document.title, url}); } catch {} return; }
  try { await navigator.clipboard.writeText(`${document.title}\n${url}`); $('share').textContent = '복사했습니다'; } catch { prompt('이 주소를 복사하세요', url); }
};
try { const d = await api('/api/schools'); $('site').textContent = d.name; draw(d.schools); initAuth(d.schools); } catch (e) { $('next').append(el('p', {className: 'err', textContent: e.message})); }
