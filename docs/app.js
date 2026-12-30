const DATA = window.DATA;
const GENRE_MAP = Object.fromEntries(DATA.genres);
const ALL_G = DATA.genres.map(g => g[0]);
const EXPLORE_G = ['travel','tech','car','economy','science','life','nature','health','news'];
const MAIN_G = ['variety','comedy','idol','music','movie','anime','game','food','vlog','fashion','sports'];
const K = {
  HIDE:'yt_hide_v2', SAVE:'yt_save_v2', SEEN:'yt_seen_v2', CAT:'yt_cat_v5',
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
const saveJSON = (k, v) => { localStorage.setItem(k, JSON.stringify(v)); window.onLocalSyncChange?.(k); };
const saveSet = (k, s) => saveJSON(k, [...s]);
const sameSet = (s, a) => s.size === a.length && a.every(x => s.has(x));

const state = {
  period:'live', mode:'long', diverse:true, unseenOnly:false, favOnly:false, expanded:false, filterCollapsed:false,
  appMode: loadBool(K.APP, IS_ANDROID || IS_IOS),
  viewMode: localStorage.getItem(K.VIEW) || 'card',
  theme: localStorage.getItem(K.THEME) || 'dark',
  font: localStorage.getItem(K.FONT) || 'md',
  cats: new Set(loadJSON(K.CAT, ALL_G).filter(g => ALL_G.includes(g))),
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
if (!state.cats.size && localStorage.getItem(K.CAT) === null) state.cats = new Set(ALL_G);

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
function setTheme(t) { state.theme = t; localStorage.setItem(K.THEME, t); window.onLocalSyncChange?.(K.THEME); applyAppearance(); renderMgr(); }
function setFont(f) { state.font = f; localStorage.setItem(K.FONT, f); window.onLocalSyncChange?.(K.FONT); applyAppearance(); renderMgr(); }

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
function applyCustomPreset(idx) { const p = state.presets[idx]; if (!p) return; state.cats = new Set(p.cats.filter(g => ALL_G.includes(g))); saveSet(K.CAT, state.cats); render(); }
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
  saveSet(K.SAVE, state.saved); render();
  showToast(`시청 완료 ${targets.length}개를 비웠습니다.`, () => { targets.forEach(id => state.saved.add(id)); saveSet(K.SAVE, state.saved); render(); });
}

function hideCh(ch) {
  if (!ch) return;
  state.hidden.add(ch); saveSet(K.HIDE, state.hidden); render();
  showToast(`'${ch}' 채널을 숨겼습니다.`, () => { state.hidden.delete(ch); saveSet(K.HIDE, state.hidden); render(); });
}
function unhideOne(btn) { const ch = btn.dataset.ch; state.hidden.delete(ch); saveSet(K.HIDE, state.hidden); render(); renderMgr(); showToast(`'${ch}' 복구 완료`); }
function clearAllHidden() {
  if (!state.hidden.size || !confirm('숨긴 채널을 모두 복구할까요?')) return;
  const bak = [...state.hidden]; state.hidden.clear(); saveSet(K.HIDE, state.hidden); render(); renderMgr();
  showToast('숨김 채널 전체 복구', () => { state.hidden = new Set(bak); saveSet(K.HIDE, state.hidden); render(); renderMgr(); });
}
function addKw() {
  const inp = document.getElementById('kwInput'), w = inp.value.trim().toLowerCase();
  if (!w) return;
  if (!state.blockedKw.includes(w)) { state.blockedKw.push(w); saveJSON(K.KW, state.blockedKw); }
  inp.value = ''; render(); renderMgr();
}
function removeKw(btn) { state.blockedKw = state.blockedKw.filter(x => x !== btn.dataset.kw); saveJSON(K.KW, state.blockedKw); render(); renderMgr(); }
function clearSeen() { if (!state.seen.size || !confirm('시청 기록을 초기화할까요?')) return; state.seen.clear(); saveSet(K.SEEN, state.seen); render(); renderMgr(); showToast('시청 기록 초기화 완료'); }

function copyText(txt, msg) {
  if (navigator.clipboard) navigator.clipboard.writeText(txt).then(() => showToast(msg)).catch(() => prompt('복사:', txt));
  else prompt('복사:', txt);
}
function shareVideo(v) {
  const url = v.sh ? `https://www.youtube.com/shorts/${v.id}` : `https://youtu.be/${v.id}`;
  if (navigator.share) navigator.share({ title: v.t, url }).catch(() => {});
  else copyText(url, '영상 링크를 복사했습니다.');
}

function openPreview(e, id) {
  e.preventDefault(); e.stopPropagation();
  const v = byId(id); if (!v) return;
  state.seen.add(id); saveSet(K.SEEN, state.seen); render();
  document.getElementById('previewTitle').textContent = v.t;
  document.getElementById('previewFrame').src = `https://www.youtube.com/embed/${id}?autoplay=1&rel=0`;
  document.getElementById('previewExtWrap').innerHTML = `<a class="m-act go" ${linkAttrs(v, true)}>▶ 유튜브 앱에서 보기</a><button class="m-act re" onclick="closePreview()">닫기</button>`;
  document.getElementById('previewModal').classList.add('open');
}
function closePreview() { document.getElementById('previewFrame').src = ''; closeModal('previewModal'); }

function openAction(id) {
  const v = byId(id); if (!v) return;
  const isFav = state.favs.has(v.ch);
  document.getElementById('actionTitle').textContent = v.t;
  document.getElementById('actionBody').innerHTML = `<div class="act-list">
    <button class="act-item" onclick="toggleFavCh(byId('${id}').ch);closeModal('actionModal')">${isFav ? '☆ 단골 채널 해제' : '⭐ 단골 채널 등록'} (${esc(v.ch)})</button>
    <button class="act-item" onclick="filterByChannel(byId('${id}').ch);closeModal('actionModal')">🔍 이 채널 영상 모아보기</button>
    <button class="act-item" onclick="closeModal('actionModal');editNote('${id}')">📝 한줄 메모 ${state.notes[id] ? '수정' : '남기기'}</button>
    <button class="act-item" onclick="copyText(byId('${id}').t,'제목을 복사했습니다.');closeModal('actionModal')">📋 영상 제목 복사</button>
    <button class="act-item" onclick="shareVideo(byId('${id}'));closeModal('actionModal')">🔗 링크 공유 / 복사</button>
    <button class="act-item" onclick="closeModal('actionModal');openThumb('${id}')">🖼️ 썸네일 크게 보기</button>
    <button class="act-item danger" onclick="hideCh(byId('${id}').ch);closeModal('actionModal')">🚫 '${esc(v.ch)}' 채널 숨기기</button>
  </div>`;
  document.getElementById('actionModal').classList.add('open');
}
function openThumb(id) {
  const v = byId(id); if (!v) return;
  document.getElementById('thumbTitle').textContent = v.t;
  document.getElementById('thumbImg').src = `https://i.ytimg.com/vi/${id}/hqdefault.jpg`;
  document.getElementById('thumbModal').classList.add('open');
}

function exportBackup() {
  const code = JSON.stringify({
    h:[...state.hidden], f:[...state.favs], s:[...state.saved], sn:[...state.seen],
    c:[...state.cats], k:state.blockedKw, p:state.presets, n:state.notes,
    t:state.theme, fn:state.font, a:state.appMode?1:0, v:state.viewMode
  });
  document.getElementById('syncBox').value = code;
  copyText(code, '전체 설정 코드를 복사했습니다.');
}
function importBackup() {
  const raw = document.getElementById('syncBox').value.trim();
  if (!raw) { alert('설정 코드를 먼저 붙여넣어 주세요.'); return; }
  try {
    const d = JSON.parse(raw);
    if (Array.isArray(d.h)) { state.hidden = new Set(d.h); saveSet(K.HIDE, state.hidden); }
    if (Array.isArray(d.f)) { state.favs = new Set(d.f); saveSet(K.FAV, state.favs); }
    if (Array.isArray(d.s)) { state.saved = new Set(d.s); saveSet(K.SAVE, state.saved); }
    if (Array.isArray(d.sn)) { state.seen = new Set(d.sn); saveSet(K.SEEN, state.seen); }
    if (Array.isArray(d.c)) { state.cats = new Set(d.c.filter(g => ALL_G.includes(g))); saveSet(K.CAT, state.cats); }
    if (Array.isArray(d.k)) { state.blockedKw = d.k; saveJSON(K.KW, d.k); }
    if (Array.isArray(d.p)) { state.presets = d.p; saveJSON(K.PRE, d.p); }
    if (d.n && typeof d.n === 'object') { state.notes = d.n; saveJSON(K.NOTE, d.n); }
    if (d.t) { state.theme = d.t; localStorage.setItem(K.THEME, d.t); window.onLocalSyncChange?.(K.THEME); }
    if (d.fn) { state.font = d.fn; localStorage.setItem(K.FONT, d.fn); window.onLocalSyncChange?.(K.FONT); }
    if (d.a !== undefined) { state.appMode = d.a === 1; localStorage.setItem(K.APP, d.a?'1':'0'); }
    if (d.v) { state.viewMode = d.v; localStorage.setItem(K.VIEW, d.v); }
    applyAppearance(); render(); renderMgr(); showToast('설정을 성공적으로 불러왔습니다!');
  } catch { alert('올바른 설정 코드 형식이 아닙니다.'); }
}

function openMgr() { renderMgr(); document.getElementById('mgrModal').classList.add('open'); }
function closeModal(id) { document.getElementById(id).classList.remove('open'); }
function renderMgr() {
  document.querySelectorAll('[data-set-theme]').forEach(b => b.classList.toggle('active', b.dataset.setTheme === state.theme));
  document.querySelectorAll('[data-set-font]').forEach(b => b.classList.toggle('active', b.dataset.setFont === state.font));
  const fArr = [...state.favs];
  document.getElementById('favCnt').textContent = fArr.length;
  document.getElementById('favList').innerHTML = fArr.length
    ? fArr.map(ch => `<div class="item-row"><span>⭐ ${esc(ch)}</span><button class="sm-btn danger" data-ch="${esc(ch)}" onclick="toggleFavCh(this.dataset.ch)">해제</button></div>`).join('')
    : '<div class="sec-sub" style="margin:0">등록된 단골 채널이 없습니다. (영상의 ⋯ 메뉴에서 등록)</div>';
  const hArr = [...state.hidden];
  document.getElementById('hidCnt').textContent = hArr.length;
  document.getElementById('hidList').innerHTML = hArr.length
    ? hArr.map(ch => `<div class="item-row"><span>${esc(ch)}</span><button class="sm-btn pri" data-ch="${esc(ch)}" onclick="unhideOne(this)">복구</button></div>`).join('')
    : '<div class="sec-sub" style="margin:0">숨긴 채널이 없습니다.</div>';
  document.getElementById('kwCnt').textContent = state.blockedKw.length;
  document.getElementById('kwList').innerHTML = state.blockedKw.length
    ? state.blockedKw.map(w => `<span class="kw-tag">${esc(w)}<button data-kw="${esc(w)}" onclick="removeKw(this)">✕</button></span>`).join('')
    : '<div class="sec-sub" style="margin:0">차단된 키워드가 없습니다.</div>';

  const gCnt = {}; let total = 0;
  DATA.videos.forEach(v => {
    if (state.seen.has(v.id) || state.saved.has(v.id)) { gCnt[v.g] = (gCnt[v.g] || 0) + 1; total++; }
  });
  const top = Object.entries(gCnt).sort((a,b) => b[1]-a[1]).slice(0, 5);
  document.getElementById('statBox').innerHTML = top.length
    ? top.map(([g, c]) => {
        const pct = Math.round(c / total * 100);
        return `<div class="stat-row"><div class="stat-top"><span>${esc(GENRE_MAP[g]||g)}</span><span>${c}편 (${pct}%)</span></div><div class="stat-bar"><div class="stat-fill" style="width:${pct}%"></div></div></div>`;
      }).join('')
    : '<div class="sec-sub" style="margin:0">영상을 보거나 저장하면 취향 분석이 표시됩니다.</div>';
}

function getMetric(v) { return state.period==='daily' ? v.p1 : state.period==='weekly' ? v.p7 : state.period==='monthly' ? v.p30 : v.sc; }

function renderHistAndTrends() {
  const curQ = document.getElementById('qInput').value.trim();
  const tEl = document.getElementById('trendBar');
  if (DATA.trends && DATA.trends.length) {
    tEl.style.display = 'flex';
    tEl.innerHTML = '<span class="h-lbl">🔥 이슈</span>' + DATA.trends.map(kw =>
      `<button class="t-chip ${curQ===kw?'active':''}" data-q="${esc(kw)}" onclick="applyQuery(this.dataset.q)">#${esc(kw)}</button>`
    ).join('');
  } else tEl.style.display = 'none';

  const hEl = document.getElementById('histBar');
  if (state.hist.length) {
    hEl.style.display = 'flex';
    hEl.innerHTML = '<span class="h-lbl">🕒 최근</span>' + state.hist.map((q, i) =>
      `<button class="t-chip ${curQ===q?'active':''}" data-q="${esc(q)}" onclick="applyQuery(this.dataset.q)">${esc(q)}<span class="x" onclick="delHist(event,${i})">×</span></button>`
    ).join('');
  } else hEl.style.display = 'none';
}

function renderPresetsAndChips(base) {
  const cur = sameSet(state.cats, ALL_G) ? 'all' : sameSet(state.cats, EXPLORE_G) ? 'explore' : sameSet(state.cats, MAIN_G) ? 'main' : state.cats.size===0 ? 'none' : '';
  let p = `<button class="pre-btn ${cur==='all'?'active':''}" onclick="applyPreset('all')">전체</button>`
    + `<button class="pre-btn explore ${cur==='explore'?'active':''}" onclick="applyPreset('explore')">🧭 낯선 분야</button>`
    + `<button class="pre-btn main ${cur==='main'?'active':''}" onclick="applyPreset('main')">🔥 대중 인기</button>`
    + `<button class="pre-btn ${cur==='none'?'active':''}" onclick="applyPreset('none')">해제</button>`;
  state.presets.forEach((pr, idx) => {
    p += `<button class="pre-btn custom ${sameSet(state.cats,pr.cats)?'active':''}" onclick="applyCustomPreset(${idx})">⭐ ${esc(pr.name)}<span class="pre-x" onclick="delCustomPreset(event,${idx})">×</span></button>`;
  });
  p += `<button class="pre-btn add" onclick="saveCustomPreset()">+ 조합저장</button>`;
  p += `<button class="pre-btn fold" onclick="toggleFold()">${state.expanded ? '접기 ▴' : '장르 '+ALL_G.length+'개 ▾'}</button>`;
  document.getElementById('presetRow').innerHTML = p;

  const cnt = {}; base.forEach(v => cnt[v.g] = (cnt[v.g] || 0) + 1);
  const el = document.getElementById('genreChips');
  el.className = state.expanded ? 'chips' : 'chips compact';
  el.innerHTML = DATA.genres.map(([k, label]) =>
    `<button class="chip ${state.cats.has(k)?'active':''}" onclick="toggleCat('${k}')">${label} ${cnt[k]||0}</button>`
  ).join('');
}

function cardHTML(v, idx) {
  const rCls = idx <= 3 ? `rank top-${idx}` : 'rank';
  let rc = '';
  if (state.period === 'live' && v.rc) {
    if (v.rc === 'NEW') rc = '<span class="rc rc-new">NEW</span>';
    else if (v.rc[0] === 'U') rc = `<span class="rc rc-up">▲ ${v.rc.slice(1)}</span>`;
    else if (v.rc[0] === 'D') rc = `<span class="rc rc-down">▼ ${v.rc.slice(1)}</span>`;
  }
  const mPill = state.period==='live' ? `🔥 ${v.hd?'시간당':'평균'} +${fmtNum(v.vel)}회`
    : state.period==='daily' ? `📈 24h +${fmtNum(v.p1)}회` : state.period==='weekly' ? `📈 7일 +${fmtNum(v.p7)}회` : `📈 30일 +${fmtNum(v.p30)}회`;
  const isFav = state.favs.has(v.ch), saved = state.saved.has(v.id), seen = state.seen.has(v.id), note = state.notes[v.id];
  const badges = [`<span class="pill g">${esc(GENRE_MAP[v.g]||v.g)}</span>`, `<span class="pill vel">${mPill}</span>`];
  if (isFav) badges.unshift('<span class="pill fav">⭐ 단골</span>');
  if (v.tp) badges.push(`<span class="pill gl">#${esc(v.tp)}</span>`);
  if (state.period==='live' && v.hd && v.br >= 1.5) badges.push(`<span class="pill boost">🚀 ${v.br}x</span>`);
  if (v.cm >= 50 && v.cr >= 0.004) badges.push('<span class="pill talk">💬 댓글폭발</span>');
  if (v.lk >= 500 && v.lr >= 0.045) badges.push('<span class="pill like">👍 호평</span>');
  if (!v.kr) badges.push('<span class="pill gl">🌐 해외</span>');

  return `<article class="card ${seen?'watched':''} ${isFav?'is-fav':''}">
    <div class="card-body">
      <a class="card-link" ${linkAttrs(v)}>
        <div class="thumb-wrap">
          <img src="${esc(v.th)}" alt="" loading="lazy" />
          <div class="rank-group"><span class="${rCls}">${idx}</span>${rc}</div>
          <button type="button" class="prev-btn" onclick="openPreview(event,'${v.id}')">▶ 미리보기</button>
          <span class="dur">${fmtDur(v.dur)}</span>
        </div>
      </a>
      <div class="info">
        <a class="card-link" ${linkAttrs(v)}><h2 class="title">${esc(v.t)}</h2></a>
        <div class="meta">
          <button type="button" class="ch-btn" data-ch="${esc(v.ch)}" onclick="filterByChannel(this.dataset.ch)">${esc(v.ch)}</button>
          <span> · ${fmtNum(v.v)}회 · ${fmtAge(v.age)}</span>
        </div>
        <div class="badges">${badges.join('')}</div>
      </div>
    </div>
    ${note ? `<div class="note-box">📝 ${esc(note)}</div>` : ''}
    <div class="footer">
      <div class="f-group">
        <button class="f-btn ${saved?'saved':''}" onclick="toggleSave('${v.id}')">${saved?'★ 저장':'☆ 저장'}</button>
        <button class="f-btn ${seen?'seen':''}" onclick="toggleSeen('${v.id}')">${seen?'✓ 시청':'○ 안봄'}</button>
        <button class="f-btn" onclick="openPreview(event,'${v.id}')">▶ 보기</button>
      </div>
      <button class="f-btn" onclick="openAction('${v.id}')">⋯ 더보기</button>
    </div>
  </article>`;
}

function render() {
  const aBtn = document.getElementById('appBtn');
  aBtn.classList.toggle('on', state.appMode);
  aBtn.textContent = state.appMode ? '📱 앱 ON' : '🌐 웹';

  const vBtn = document.getElementById('viewBtn');
  vBtn.textContent = state.viewMode==='grid' ? '⊞ 2열' : state.viewMode==='list' ? '☰ 리스트' : '▦ 카드';
  vBtn.classList.toggle('on', state.viewMode !== 'card');

  document.getElementById('divBtn').classList.toggle('on', state.diverse);
  document.getElementById('unseenBtn').classList.toggle('on', state.unseenOnly);
  document.getElementById('favOnlyBtn').classList.toggle('on', state.favOnly);
  const mgrN = state.hidden.size + state.blockedKw.length;
  document.getElementById('mgrBtn').textContent = mgrN ? `⚙️ 관리(${mgrN})` : '⚙️ 관리';
  document.getElementById('savedCnt').textContent = state.saved.size;
  document.getElementById('filterBox').style.display = state.mode === 'saved' ? 'none' : 'block';

  let items = [];
  const savedBar = document.getElementById('savedBar');
  if (state.mode === 'saved') {
    items = DATA.videos.filter(v => state.saved.has(v.id));
    savedBar.classList.toggle('show', items.length > 0);
    if (items.length) {
      const ids = items.slice(0, 50).map(v => v.id).join(',');
      document.getElementById('playAllBtn').href = `https://www.youtube.com/watch_videos?video_ids=${ids}`;
    }
  } else {
    savedBar.classList.remove('show');
    renderHistAndTrends();
    const sh = state.mode === 'shorts' ? 1 : 0;
    const base = DATA.videos.filter(v => {
      if (v.sh !== sh || getMetric(v) <= 0 || state.hidden.has(v.ch)) return false;
      if (state.blockedKw.length) {
        const hay = (v.t + ' ' + v.ch + ' ' + (v.tp || '')).toLowerCase();
        if (state.blockedKw.some(kw => hay.includes(kw))) return false;
      }
      return true;
    });
    renderPresetsAndChips(base);

    const q = document.getElementById('qInput').value.trim().toLowerCase();
    const dur = document.getElementById('durSel').value;
    const sort = document.getElementById('sortSel').value;
    const reg = document.getElementById('regSel').value;
    const minV = Number(document.getElementById('minViewSel').value);
    const maxAge = Number(document.getElementById('ageSel').value);
    const badge = document.getElementById('badgeSel').value;

    items = base.filter(v => {
      if (!state.cats.has(v.g)) return false;
      if (state.unseenOnly && state.seen.has(v.id)) return false;
      if (state.favOnly && !state.favs.has(v.ch)) return false;
      if (reg === 'kr' && !v.kr) return false;
      if (reg === 'global' && v.kr) return false;
      if (minV && v.v < minV) return false;
      if (maxAge && v.age > maxAge) return false;
      if (badge === 'boost' && !(v.hd && v.br >= 1.5)) return false;
      if (badge === 'talk' && !(v.cm >= 50 && v.cr >= 0.004)) return false;
      if (badge === 'like' && !(v.lk >= 500 && v.lr >= 0.045)) return false;
      if (q && !(v.t.toLowerCase().includes(q) || v.ch.toLowerCase().includes(q) || v.src.toLowerCase().includes(q) || (v.tp || '').toLowerCase().includes(q))) return false;
      if (state.mode === 'long') {
        if (dur === 's' && v.dur >= 600) return false;
        if (dur === 'm' && (v.dur < 600 || v.dur > 1800)) return false;
        if (dur === 'l' && v.dur <= 1800) return false;
      }
      return true;
    });

    items.sort((a, b) => sort==='views' ? b.v-a.v : sort==='boost' ? b.br-a.br : sort==='like' ? b.lr-a.lr
      : sort==='talk' ? b.cr-a.cr : sort==='new' ? a.age-b.age : getMetric(b)-getMetric(a));

    if (state.diverse) {
      const gC = {}, sC = {}, cC = {}, picked = [];
      const capG = state.cats.size >= 4;
      for (const v of items) {
        if ((cC[v.ch]||0) >= 2) continue;
        if (capG && (gC[v.g]||0) >= 5) continue;
        if (v.src.startsWith('#') && (sC[v.src]||0) >= 3) continue;
        picked.push(v);
        cC[v.ch]=(cC[v.ch]||0)+1; gC[v.g]=(gC[v.g]||0)+1;
        if (v.src.startsWith('#')) sC[v.src]=(sC[v.src]||0)+1;
        if (picked.length >= 120) break;
      }
      items = picked;
    } else items = items.slice(0, 200);
  }

  state.currentItems = items;
  const unseenCnt = items.filter(v => !state.seen.has(v.id)).length;
  document.getElementById('countText').textContent = `${items.length}개 (안 본 영상 ${unseenCnt}개)`;
  document.getElementById('nextUpdateText').innerHTML = `${getNextUpdateStr()}<button class="ref-btn" onclick="location.reload()">↻</button>`;

  const listEl = document.getElementById('list');
  listEl.className = state.viewMode==='grid' ? 'list grid-view' : state.viewMode==='list' ? 'list compact-view' : 'list';
  listEl.innerHTML = items.length
    ? items.map((v, i) => cardHTML(v, i + 1)).join('')
    : '<div class="empty">조건에 맞는 영상이 없습니다.<br/>필터를 넓히거나 ↺ 초기화를 눌러보세요.</div>';
}

function pickRandom() {
  const pool = state.currentItems.filter(v => !state.seen.has(v.id));
  const src = pool.length ? pool : state.currentItems;
  if (!src.length) { alert('추천할 영상이 없습니다. 필터를 넓혀보세요!'); return; }
  const v = src[Math.floor(Math.random() * src.length)];
  document.getElementById('randBody').innerHTML = `
    <div class="thumb-wrap" style="border-radius:10px;margin-bottom:10px">
      <img src="${esc(v.th)}" alt="" /><span class="dur">${fmtDur(v.dur)}</span>
    </div>
    <div style="font-size:15px;font-weight:800;line-height:1.38;margin-bottom:5px">${esc(v.t)}</div>
    <div class="meta">${esc(v.ch)} · ${esc(GENRE_MAP[v.g]||v.g)} · 조회수 ${fmtNum(v.v)}회</div>
    <div class="modal-btns">
      <a class="m-act go" ${linkAttrs(v)}>▶ 유튜브로 보기</a>
      <button class="m-act re" onclick="pickRandom()">🎲 다시 뽑기</button>
    </div>`;
  document.getElementById('randModal').classList.add('open');
}

window.addEventListener('scroll', () => {
  document.getElementById('topFab').classList.toggle('show', window.scrollY > 360);
}, { passive: true });

window.reloadStateFromStorage = () => {
  state.theme = localStorage.getItem(K.THEME) || 'dark';
  state.font = localStorage.getItem(K.FONT) || 'md';
  state.cats = new Set(loadJSON(K.CAT, ALL_G).filter(g => ALL_G.includes(g)));
  state.hidden = new Set(loadJSON(K.HIDE, []));
  state.favs = new Set(loadJSON(K.FAV, []));
  state.saved = new Set(loadJSON(K.SAVE, []));
  state.seen = new Set(loadJSON(K.SEEN, []));
  state.blockedKw = loadJSON(K.KW, []);
  state.presets = loadJSON(K.PRE, []);
  state.notes = loadJSON(K.NOTE, {});
  state.hist = loadJSON(K.HIST, []);
  applyAppearance();
  render();
  if (document.getElementById('mgrModal').classList.contains('open')) renderMgr();
};

applyAppearance();
render();
