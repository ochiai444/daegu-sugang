import {$} from '/assets/common.js';
$('forget').onclick = async () => {
  const session = localStorage.getItem('session');
  if (!confirm('챗봇 대화와 제보를 모두 지울까요? 되돌릴 수 없습니다.')) return;
  if (session) {
    const r = await fetch('/api/me', {method: 'DELETE', headers: {'X-Session-Id': session}}).catch(() => null);
    if (!r?.ok) { $('msg').textContent = '지우지 못했습니다. 잠시 후 다시 시도해 주세요.'; return; }
    localStorage.removeItem('session');
  }
  $('msg').textContent = '모두 지웠습니다.';
};
