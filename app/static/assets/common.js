// 서버에서 온 글은 항상 textContent로만 넣는다
export const $ = id => document.getElementById(id);
export function el(tag, props = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null) continue;
    if (k in e) e[k] = v; else e.setAttribute(k, v);
  }
  e.append(...children.filter(c => c != null));
  return e;
}
export async function api(url, body, headers = {}) {
  const r = await fetch(url, body ? {method: 'POST', headers: {'Content-Type': 'application/json', ...headers}, body: JSON.stringify(body)} : {headers});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '요청을 처리하지 못했습니다. 입력한 내용을 확인해 주세요.');
  return data;
}
export const day = utc => new Date(utc.replace(' ', 'T') + 'Z').toLocaleDateString('ko-KR', {timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit'});
