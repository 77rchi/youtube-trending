const DATA = window.DATA;
const GENRE_MAP = Object.fromEntries(DATA.genres);
const ALL_G = DATA.genres.map(g => g[0]);
const EXPLORE_G = ['home','camp','inst','car','science','history','psych','book','job','craft','art','pet','nature','health','mystery','world'];
const MAIN_G = ['sketch','variety','idol','movie','anime','food','travel','vlog','game','music','tech','economy','fashion','sports'];
const K = {
  HIDE:'yt_hide_v2', SAVE:'yt_save_v2', SEEN:'yt_seen_v2', CAT:'yt_cat_v4',
  APP:'yt_app_v1', KW:'yt_kw_v1', PRE:'yt_preset_v1', VIEW:'yt_view_v2',
  FAV:'yt_fav_v1', NOTE:'yt_note_v1', THEME:'yt_theme_v1', FONT:'yt_font_v1', HIST:'yt_hist_v1'
};

const UA = navigator.userAgent || '';
const IS_IOS = /iPhone|iPad|iPod/i.test(UA) || (/Macintosh/i.test(UA) && navigator.maxTouchPoints > 1);
const IS_ANDROID = /Android|SamsungBrowser|SM-|Galaxy/i.test(UA)
  || (/Linux/i.test(UA) && navigator.maxTouchPoints > 0 && !IS_IOS)
  || (navigator.userAgentData && navigator.userAgentData.platform === 'Android');

const loadBool = (k, d) => { const v = localStorage.getItem(k); return v === null ? d : v === '1'; };
const loadJSON = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k)); return v ?? d; } catch { return d; } };
const saveJSON = (k, v) => localStorage.setItem(k, JSON.stringify(v));
const saveSet = (k, s) => saveJSON(k, [...s]);
const sameSet = (s, a) => s.size === a.length && a.every(x => s.has(x));

const state = {
  period:'live', mode:'long', diverse:true, unseenOnly:false, favOnly:false, expanded:false, filterCollapsed:false,
  appMode: loadBool(K.APP, IS_ANDROID || IS_IOS),
  viewMode: localStorage.getItem(K.VIEW) || 'card',
  theme: localStorage.getItem(K.THEME) || 'dark',
  font: localStorage.getItem(K.FONT) || 'md',
  cats: new Set(loadJSON(K.CAT, ALL_G)),
  hidden: new Set(loadJSON(K.HIDE, [])),
  favs: new Set(loadJSON(K.FAV, [])),
  saved: new Set(loadJSON(K.SAVE, [])),
  seen: new Set(loadJSON(K.SEEN, [])),
  blockedKw: loadJSON(K.KW, []),
  presets: loadJSON(K.PRE, []),
  notes: loadJSON(K.NOTE, {}),
  hist: loadJSON(K.HIST, []),
  currentItems: [],
};

const esc = s => String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtNum = n => n >= 1e8 ? (n/1e8).toFixed(1).replace(/\.0$/,'')+'억' : n >= 1e4 ? (n/1e4).toFixed(1).replace(/\.0$/,'')+'만' : n.toLocaleString();
const fmtDur = s => { const h=Math.floor(s/3600), m=Math.floor((s%3600)/60), sec=s%60; return h ? `${h}:${String(m).padStart(2,'0')}:${String(sec).padStart(2,'0')}` : `${m}:${String(sec).padStart(2,'0')}`; };
const fmtAge = h => h < 1 ? Math.max(Math.round(h*60),1)+'분 전' : h < 24 ? Math.floor(h)+'시간 전' : Math.floor(h/24)+'일 전';
const byId = id => DATA.videos.find(v => v.id === id);

let toastTimer = null;
function showToast(msg, undoFn) {
  const t = document.getElementById('toast'), u = document.getElementById('toastUndo');
  document.getElementById('toastMsg').textContent = msg;
  if (undoFn) { u.style.display = 'inline'; u.onclick = () => { undoFn(); t.classList.remove('show'); }; }
  else u.style.display = 'none';
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 3600);
}

function applyAppearance() {
  document.documentElement.dataset.theme = state.theme;
  document.documentElement.dataset.font = state.font;
  const mc = document.querySelector('meta[name="theme-color"]');
  if (mc) mc.content = state.theme === 'light' ? '#f4f5f7' : state.theme === 'oled' ? '#000000' : '#0f0f0f';
}
function setTheme(t) { state.theme = t; localStorage.setItem(K.THEME, t); applyAppearance(); renderMgr(); }
function setFont(f) { state.font = f; localStorage.setItem(K.FONT, f); applyAppearance(); renderMgr(); }

function getNextUpdateStr() {
  const kst = new Date(Date.now() + 9 * 3600000);
  const minsNow = kst.getUTCHours() * 60 + kst.getUTCMinutes();
  const slots = [180, 540, 900, 1260, 1620];
  const next = slots.find(s => s > minsNow) || 1620;
  const diff = next - minsNow;
  const h = Math.floor(diff / 60), m = diff % 60;
  return h ? `다음 갱신 약 ${h}시간 ${m}분 뒤` : `다음 갱신 약 ${m}분 뒤`;
}

function linkAttrs(v, closePrev = false) {
  const path = v.sh ? ('shorts/' + v.id) : ('watch?v=' + v.id);
  const web = 'https://www.youtube.com/' + path;
  const clk = closePrev ? `markSeen('${v.id}',this);closePreview()` : `markSeen('${v.id}',this)`;
  if (state.appMode) {
    if (IS_IOS) return `href="${web}" onclick="${clk}"`;
    const intent = `intent://www.youtube.com/${path}#Intent;scheme=https;action=android.intent.action.VIEW;package=com.google.android.youtube;S.browser_fallback_url=${encodeURIComponent(web)};end`;
    return `href="${intent}" onclick="${clk}"`;
  }
  return `href="${web}" target="_blank" rel="noopener" onclick="${clk}"`;
}

function markSeen(id, el) {
  state.seen.add(id); saveSet(K.SEEN, state.seen);
  const card = el && el.closest && el.closest('.card');
  if (card) card.classList.add('watched');
}

function toggleAppMode() { state.appMode = !state.appMode; localStorage.setItem(K.APP, state.appMode ? '1' : '0'); render(); }
function cycleView() {
  const order = ['card', 'list', 'grid'];
  state.viewMode = order[(order.indexOf(state.viewMode) + 1) % 3];
  localStorage.setItem(K.VIEW, state.viewMode); render();
}
function toggleFold() { state.expanded = !state.expanded; render(); }
function toggleFilterBox() {
  state.filterCollapsed = !state.filterCollapsed;
  document.getElementById('filterBox').classList.toggle('collapsed', state.filterCollapsed);
  document.getElementById('filterToggleBtn').textContent = state.filterCollapsed ? '필터 펼치기 ▾' : '필터 접기 ▴';
}
function resetAllFilters() {
  document.getElementById('qInput').value = '';
  ['durSel','sortSel','regSel','badgeSel'].forEach(id => document.getElementById(id).value = id==='sortSel'?'default':'all');
  ['minViewSel','ageSel'].forEach(id => document.getElementById(id).value = '0');
  state.unseenOnly = false; state.favOnly = false; state.diverse = true; state.cats = new Set(ALL_G);
  saveSet(K.CAT, state.cats); render(); showToast('필터를 초기화했습니다.');
}

function setPeriod(p) { state.period = p; document.querySelectorAll('.p-btn').forEach(b => b.classList.toggle('active', b.dataset.p === p)); render(); scrollTo({top:0,behavior:'smooth'}); }
function setMode(m) { state.mode = m; document.querySelectorAll('.m-btn').forEach(b => b.classList.toggle('active', b.dataset.m === m)); render(); scrollTo({top:0,behavior:'smooth'}); }
function toggleDiv() { state.diverse = !state.diverse; render(); }
function toggleUnseen() { state.unseenOnly = !state.unseenOnly; render(); }
function toggleFavOnly() { state.favOnly = !state.favOnly; render(); }
function toggleCat(g) { state.cats.has(g) ? state.cats.delete(g) : state.cats.add(g); saveSet(K.CAT, state.cats); render(); }

function applyPreset(type) {
  state.cats = new Set(type==='all' ? ALL_G : type==='explore' ? EXPLORE_G : type==='main' ? MAIN_G : []);
  saveSet(K.CAT, state.cats); render();
}
function applyCustomPreset(idx) { const p = state.presets[idx]; if (!p) return; state.cats = new Set(p.cats); saveSet(K.CAT, state.cats); render(); }
function saveCustomPreset() {
  if (!state.cats.size) { alert('먼저 장르를 1개 이상 선택해 주세요.'); return; }
  const name = prompt('현재 장르 조합 이름 (예: 밥친구, 자기전):');
  if (!name || !name.trim()) return;
  state.presets.push({ name: name.trim().slice(0, 12), cats: [...state.cats] });
  saveJSON(K.PRE, state.presets); render(); showToast(`'${name.trim()}' 조합을 저장했습니다.`);
}
function delCustomPreset(e, idx) {
  e.stopPropagation();
  const p = state.presets[idx]; if (!p || !confirm(`'${p.name}' 조합을 삭제할까요?`)) return;
  state.presets.splice(idx, 1); saveJSON(K.PRE, state.presets); render();
}

function recordSearch() {
  const q = document.getElementById('qInput').value.trim();
  if (q.length < 2) return;
  state.hist = [q, ...state.hist.filter(x => x !== q)].slice(0, 6);
  saveJSON(K.HIST, state.hist); renderHistAndTrends();
}
function applyQuery(q) {
  const inp = document.getElementById('qInput');
  inp.value = inp.value.trim() === q ? '' : q;
  if (inp.value) { state.mode = state.mode === 'saved' ? 'long' : state.mode; recordSearch(); }
  render();
}
function delHist(e, idx) { e.stopPropagation(); state.hist.splice(idx, 1); saveJSON(K.HIST, state.hist); renderHistAndTrends(); }
function filterByChannel(ch) {
  if (state.mode === 'saved') setMode('long');
  const inp = document.getElementById('qInput');
  inp.value = ch; render(); scrollTo({top:0,behavior:'smooth'});
  showToast(`'${ch}' 채널 영상만 표시합니다.`, () => { inp.value = ''; render(); });
}

function toggleSave(id) {
  const was = state.saved.has(id);
  was ? state.saved.delete(id) : state.saved.add(id);
  saveSet(K.SAVE, state.saved); render();
  if (was) showToast('저장함에서 제거했습니다.', () => { state.saved.add(id); saveSet(K.SAVE, state.saved); render(); });
  else showToast('저장함에 담았습니다.');
}
function toggleSeen(id) { state.seen.has(id) ? state.seen.delete(id) : state.seen.add(id); saveSet(K.SEEN, state.seen); render(); }
function toggleFavCh(ch) {
  const was = state.favs.has(ch);
  was ? state.favs.delete(ch) : state.favs.add(ch);
  saveSet(K.FAV, state.favs); render(); renderMgr();
  showToast(was ? `'${ch}' 단골 해제` : `'${ch}' ⭐ 단골 채널 등록!`);
}
function editNote(id) {
  const cur = state.notes[id] || '';
  const txt = prompt('이 영상에 남길 한줄 메모 (비우면 삭제):', cur);
  if (txt === null) return;
  if (txt.trim()) { state.notes[id] = txt.trim().slice(0, 80); state.saved.add(id); saveSet(K.SAVE, state.saved); }
  else delete state.notes[id];
  saveJSON(K.NOTE, state.notes); render(); showToast(txt.trim() ? '메모를 저장했습니다.' : '메모를 삭제했습니다.');
}
function clearWatchedSaved() {
  const targets = [...state.saved].filter(id => state.seen.has(id));
  if (!targets.length) { showToast('저장함에 시청 완료한 영상이 없습니다.'); return; }
  targets.forEach(id => state.saved.delete(id));
  saveSet(K.
