// 로그인 창과 머리말의 로그인 상태. 홈과 게시판이 함께 쓴다.
import {$, el, api} from '/assets/common.js';
export let user = null;
export let verification = false;
let schools = [], changed = () => {};

const field = (label, props) => el('label', {className: 'field'}, label, el(props.options ? 'select' : 'input', props.options ? {id: props.id, required: true} : props));
const dlg = el('dialog', {className: 'auth', 'aria-labelledby': 'authTitle'});
document.body.append(dlg);

function draw() {
  $('account').replaceChildren(...(user
    ? [el('button', {className: 'btn line', onclick: openAccount}, user.nickname, verification && !user.verified ? el('span', {className: 'need', textContent: ' (인증 필요)'}) : null)]
    : [el('button', {className: 'btn', textContent: '로그인', onclick: () => openLogin()})]));
}
function open(...children) {
  children = children.filter(Boolean);
  dlg.replaceChildren(el('button', {className: 'x', textContent: '닫기', type: 'button', onclick: () => dlg.close()}), ...children);
  if (!dlg.open) dlg.showModal();
}
export function openLogin(schoolId) {
  const msg = el('p', {className: 'err', role: 'alert'}), send = el('button', {className: 'btn', textContent: '로그인'});
  const again = field('비밀번호 한 번 더', {id: 'aConfirm', type: 'password', maxLength: 100, autocomplete: 'new-password'}); again.hidden = true;
  const title = el('h2', {id: 'authTitle', textContent: '대학과 학번으로 로그인'});
  const form = el('form', {}, title,
    field('대학교', {id: 'aSchool', options: true}),
    field('학번', {id: 'aNumber', required: true, inputMode: 'numeric', pattern: '[A-Za-z0-9]{5,12}', title: '학번 5~12자리', autocomplete: 'username'}),
    field('이 사이트 비밀번호 (8자 이상)', {id: 'aPassword', type: 'password', required: true, maxLength: 100, autocomplete: 'current-password'}),
    again, el('p', {className: 'note', textContent: '학교 포털 비밀번호는 입력하지 마세요. 학번은 알아볼 수 없게 바꿔 저장하고 다른 사람에게 보이지 않습니다.'}),
    verification ? el('p', {className: 'note', textContent: '가입한 뒤 학교 이메일로 인증하면 게시판에 글을 쓸 수 있습니다.'}) : '', msg, send);
  form.onsubmit = async e => {
    e.preventDefault(); send.disabled = true; msg.textContent = '';
    try {
      const r = await api('/api/login', {school: $('aSchool').value, number: $('aNumber').value.trim(), password: $('aPassword').value, confirm: again.hidden ? null : $('aConfirm').value});
      if (r.status === 'new') {
        again.hidden = false; $('aConfirm').required = true; title.textContent = '처음 오셨네요'; send.textContent = '가입하고 로그인';
        msg.textContent = '처음 쓰는 학번입니다. 학번이 맞는지 확인하고 비밀번호를 한 번 더 입력하면 가입됩니다.'; $('aConfirm').focus();
      } else { user = r.user; draw(); dlg.close(); changed(user, true); if (verification && !user.verified) openVerify(); }
    } catch (x) { msg.textContent = x.message; }
    send.disabled = false;
  };
  // 학번이나 학교를 고치면 가입 확인을 처음부터 다시 한다
  form.oninput = e => { if (['aSchool', 'aNumber'].includes(e.target.id) && !again.hidden) { again.hidden = true; $('aConfirm').required = false; $('aConfirm').value = ''; title.textContent = '대학과 학번으로 로그인'; send.textContent = '로그인'; msg.textContent = ''; } };
  open(form, verification ? el('button', {className: 'link', textContent: '비밀번호를 잊었거나, 내 학번이 이미 가입되어 있나요?', onclick: () => openReset($('aSchool').value, $('aNumber').value)}) : '');
  $('aSchool').append(el('option', {value: '', textContent: '선택하세요'}), ...schools.map(s => el('option', {value: s.id, textContent: s.name})));
  $('aSchool').value = schoolId || ''; (schoolId ? $('aNumber') : $('aSchool')).focus();
}
const codeField = () => field('인증번호 6자리', {id: 'vCode', required: true, inputMode: 'numeric', pattern: '[0-9]{6}', maxLength: 6, autocomplete: 'one-time-code'});
const sent = r => r.test_code ? `시험 모드라 메일을 보내지 않았습니다. 인증번호: ${r.test_code}` : '인증번호를 보냈습니다. 메일이 안 보이면 스팸함도 확인해 주세요. 10분 안에 입력해야 합니다.';
const domains = id => schools.find(s => s.id === id)?.email_domains.map(d => '@' + d).join(', ') || '';
// 두 단계 양식: 첫 제출은 메일 발송, 두 번째 제출은 번호 확인
function twoStep(title, intro, first, second, send, confirm) {
  const msg = el('p', {className: 'err', role: 'alert'}), ok = el('p', {role: 'status'}), b = el('button', {className: 'btn', textContent: '인증번호 받기'}), again = el('button', {className: 'link', type: 'button', textContent: '인증번호 다시 받기', hidden: true});
  const form = el('form', {}, el('h2', {id: 'authTitle', textContent: title}), intro, ...first, ok, msg, b, again); let step = 1;
  const run = async f => { b.disabled = again.disabled = true; msg.textContent = ''; try { await f(); } catch (x) { msg.textContent = x.message; } b.disabled = again.disabled = false; };
  const mail = () => run(async () => { ok.textContent = sent(await send()); if (step === 1) { step = 2; ok.before(...second); b.textContent = '확인'; again.hidden = false; $('vCode').focus(); } });
  again.onclick = mail; form.onsubmit = e => { e.preventDefault(); if (step === 1) mail(); else run(confirm); };
  open(form);
}
export function openVerify() {
  twoStep('학교 이메일 인증', el('p', {className: 'note', textContent: `게시판에 글을 쓰려면 재학생 확인이 필요합니다. 사용할 수 있는 주소: ${domains(user.school)}`}),
    [field('학교 이메일', {id: 'vEmail', type: 'email', required: true, maxLength: 200, autocomplete: 'email'})], [codeField()],
    () => api('/api/verify/send', {email: $('vEmail').value}),
    async () => { user = (await api('/api/verify/confirm', {code: $('vCode').value})).user; draw(); dlg.close(); changed(user, false); });
  $('vEmail').focus();
}
function openReset(schoolId, number) {
  twoStep('비밀번호 다시 정하기', el('p', {className: 'note', textContent: '가입할 때 인증한 학교 이메일로 확인합니다. 아직 인증하지 않은 학번이라면 본인의 학교 이메일로 되찾을 수 있습니다.'}),
    [field('대학교', {id: 'rsSchool', options: true}), field('학번', {id: 'rsNumber', required: true, pattern: '[A-Za-z0-9]{5,12}', maxLength: 12}), field('학교 이메일', {id: 'rsEmail', type: 'email', required: true, maxLength: 200})],
    [codeField(), field('새 비밀번호 (8자 이상)', {id: 'rsPassword', type: 'password', required: true, maxLength: 100, autocomplete: 'new-password'})],
    () => api('/api/reset/send', {school: $('rsSchool').value, number: $('rsNumber').value.trim(), email: $('rsEmail').value}),
    async () => { await api('/api/reset/confirm', {school: $('rsSchool').value, number: $('rsNumber').value.trim(), code: $('vCode').value, password: $('rsPassword').value}); const s = $('rsSchool').value, n = $('rsNumber').value; openLogin(s); $('aNumber').value = n; $('aPassword').focus(); });
  $('rsSchool').append(el('option', {value: '', textContent: '선택하세요'}), ...schools.map(s => el('option', {value: s.id, textContent: s.name}))); $('rsSchool').value = schoolId; $('rsNumber').value = number;
}
function openAccount() {
  const msg = el('p', {className: 'err', role: 'alert'}), pw = el('input', {type: 'password', id: 'dPassword', required: true, autocomplete: 'current-password'});
  const remove = el('form', {}, el('label', {className: 'field'}, '탈퇴하려면 비밀번호를 입력하세요', pw), msg, el('button', {className: 'btn line', textContent: '탈퇴하고 내 글 모두 지우기'}));
  remove.onsubmit = async e => {
    e.preventDefault(); if (!confirm('계정과 쓴 글, 댓글을 모두 지웁니다. 되돌릴 수 없습니다.')) return;
    try { await api('/api/account/delete', {password: pw.value}); location.reload(); } catch (x) { msg.textContent = x.message; }
  };
  open(el('h2', {id: 'authTitle', textContent: user.nickname}), el('p', {textContent: schools.find(s => s.id === user.school)?.name || ''}),
    el('p', {className: 'note', textContent: '게시판에는 이 별명만 보입니다.'}),
    verification ? user.verified ? el('p', {}, el('span', {className: 'tag done', textContent: '재학생 인증 완료'})) : el('button', {className: 'btn sunny', textContent: '학교 이메일 인증하기', onclick: openVerify}) : null,
    el('button', {className: 'btn', textContent: '로그아웃', onclick: async () => { await api('/api/logout', {}).catch(() => {}); location.reload(); }}), el('hr'), remove);
}
export async function initAuth(list, onChange = () => {}) {
  schools = list; changed = onChange;
  try { ({user, verification} = await api('/api/session')); } catch {}
  draw(); return user;
}
