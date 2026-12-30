const firebaseConfig = {
  apiKey: "AIzaSyAOYJLyP27LdDZ9NNauomuiC9iDe4v96rM",
  authDomain: "trending-93ece.firebaseapp.com",
  projectId: "trending-93ece",
  storageBucket: "trending-93ece.firebasestorage.app",
  messagingSenderId: "176010603191",
  appId: "1:176010603191:web:670216cdf065ad6f1abb32"
};

const GOOGLE_CLIENT_ID = "176010603191-ik78jgi9b8q86mng2kc5hl4amje9q5d5.apps.googleusercontent.com";

const SYNC_KEYS = [
  "yt_hide_v2", "yt_save_v2", "yt_seen_v2", "yt_cat_v5",
  "yt_kw_v1", "yt_preset_v1", "yt_fav_v1", "yt_note_v1",
  "yt_theme_v1", "yt_font_v1", "yt_hist_v1"
];
const SET_KEYS = new Set(["yt_hide_v2", "yt_save_v2", "yt_seen_v2", "yt_fav_v1", "yt_kw_v1"]);
const META_KEY = "yt_sync_meta_v2";
const FB_VER = "10.14.1";

let fb = null, fbPromise = null, currentUser = null, unsubSnap = null, tokenClient = null;
let isApplying = false, snapReady = false, saveTimer = null;
const dirtyKeys = new Set();

const escTxt = s => String(s || "").replace(/[&<>"']/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));

function hasSavedAuthSession() {
  try {
    for (let i = 0; i < localStorage.length; i++) {
      if ((localStorage.key(i) || "").startsWith("firebase:authUser:")) return true;
    }
  } catch {}
  return false;
}

function loadMeta() {
  try {
    const m = JSON.parse(localStorage.getItem(META_KEY));
    if (m && typeof m === "object" && m.ts) return m;
  } catch {}
  return { uid: "", ts: {} };
}
function saveMeta(m) { try { localStorage.setItem(META_KEY, JSON.stringify(m)); } catch {} }

function parseCloudKeys(raw) {
  if (!raw) return {};
  if (raw.keys && typeof raw.keys === "object") return raw.keys;
  const out = {}, fallbackT = Number(raw.updatedAt || 1);
  if (raw.data && typeof raw.data === "object") {
    Object.entries(raw.data).forEach(([k, v]) => { out[k] = { v, t: fallbackT }; });
  }
  return out;
}

function mergeKeyValue(k, localV, cloudV) {
  if (localV === null) return cloudV;
  if (cloudV === null) return localV;
  try {
    if (SET_KEYS.has(k)) {
      const a = JSON.parse(cloudV), b = JSON.parse(localV);
      if (Array.isArray(a) && Array.isArray(b)) return JSON.stringify([...new Set([...a, ...b])]);
    }
    if (k === "yt_note_v1") return JSON.stringify({ ...JSON.parse(localV), ...JSON.parse(cloudV) });
    if (k === "yt_preset_v1") {
      const map = new Map();
      JSON.parse(localV).forEach(p => map.set(p.name, p));
      JSON.parse(cloudV).forEach(p => map.set(p.name, p));
      return JSON.stringify([...map.values()]);
    }
  } catch {}
  return cloudV;
}

function loginBtnHTML() {
  return `<button type="button" onclick="cloudLogin()" style="width:100%;display:flex;align-items:center;justify-content:center;gap:8px;padding:10px 14px;border-radius:10px;border:1px solid #dadce0;background:#ffffff;color:#1f1f1f;font-size:13px;font-weight:800;cursor:pointer;">
    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/>
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/>
      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"/>
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/>
    </svg>
    <span>구글 계정으로 로그인</span>
  </button>`;
}

function renderSyncUI(user, statusText = "") {
  const box = document.getElementById("cloudSyncBox");
  const mgrBtn = document.getElementById("mgrBtn");
  if (mgrBtn) mgrBtn.classList.toggle("on", !!user);
  if (!box) return;

  if (!firebaseConfig.apiKey || firebaseConfig.apiKey.includes("여기에")) {
    box.innerHTML = `<div class="sec-sub" style="margin:0">docs/sync.js 상단에 본인 firebaseConfig 값을 입력해 주세요.</div>`;
    return;
  }
  if (!user) {
    box.innerHTML = `
      <div class="sec-sub">${escTxt(statusText || "구글 계정으로 로그인하면 숨긴 채널·저장함·설정이 저장되어 다른 기기나 시크릿모드에서도 그대로 이어 쓸 수 있어요.")}</div>
      ${loginBtnHTML()}`;
  } else {
    box.innerHTML = `
      <div class="item-row" style="margin-bottom:8px">
        <span>✅ ${escTxt(user.email || user.displayName)}</span>
        <button class="sm-btn danger" onclick="cloudLogout()">로그아웃</button>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
        <span class="sec-sub" style="margin:0">${escTxt(statusText || "✓ 내 설정 자동 저장 중")}</span>
        <div style="display:flex;gap:5px">
          <button class="sm-btn" onclick="cloudForcePull()">📥 불러오기</button>
          <button class="sm-btn pri" onclick="cloudForcePush()">📤 지금 저장</button>
        </div>
      </div>`;
  }
}

async function ensureFirebase() {
  if (fb) return fb;
  if (!firebaseConfig.apiKey || firebaseConfig.apiKey.includes("여기에")) return null;
  if (!fbPromise) {
    fbPromise = (async () => {
      const [appMod, authMod, fsMod] = await Promise.all([
        import(`https://www.gstatic.com/firebasejs/${FB_VER}/firebase-app.js`),
        import(`https://www.gstatic.com/firebasejs/${FB_VER}/firebase-auth.js`),
        import(`https://www.gstatic.com/firebasejs/${FB_VER}/firebase-firestore.js`),
      ]);
      const app = appMod.initializeApp(firebaseConfig);
      let auth;
      try {
        auth = authMod.initializeAuth(app, { persistence: [authMod.browserLocalPersistence, authMod.inMemoryPersistence] });
      } catch {
        auth = authMod.getAuth(app);
      }
      const db = fsMod.getFirestore(app);
      fb = { auth, db, authMod, fsMod };
      authMod.onAuthStateChanged(auth, user => {
        currentUser = user;
        if (user) startRealtimeSync(user);
        else {
          if (unsubSnap) { unsubSnap(); unsubSnap = null; }
          renderSyncUI(null);
        }
      });
      return fb;
    })();
  }
  return fbPromise;
}

window.cloudLogin = () => {
  if (!firebaseConfig.apiKey || firebaseConfig.apiKey.includes("여기에")) {
    alert("docs/sync.js에 firebaseConfig 값을 먼저 입력해 주세요.");
    return;
  }
  // 팝업 차단을 피하기 위해 Firebase는 백그라운드로 로드하고 구글 로그인 팝업을 즉시 실행
  ensureFirebase();

  if (!window.google || !window.google.accounts || !window.google.accounts.oauth2) {
    renderSyncUI(null, "구글 로그인 모듈 연결 중... 잠시 후 다시 눌러주세요.");
    return;
  }
  if (!tokenClient) {
    tokenClient = window.google.accounts.oauth2.initTokenClient({
      client_id: GOOGLE_CLIENT_ID,
      scope: "openid email profile",
      callback: async (resp) => {
        if (resp.error) {
          if (resp.error !== "popup_closed_by_user") alert("구글 로그인 오류: " + resp.error);
          return;
        }
        if (!resp.access_token) return;
        renderSyncUI(null, "로그인 처리 중...");
        try {
          const ctx = await ensureFirebase();
          const cred = ctx.authMod.GoogleAuthProvider.credential(null, resp.access_token);
          await ctx.authMod.signInWithCredential(ctx.auth, cred);
          if (window.showToast) window.showToast("✅ 로그인 완료! 내 설정이 자동 저장됩니다.");
        } catch (e) {
          console.error(e);
          alert("로그인 연결 실패: " + e.message);
          renderSyncUI(null);
        }
      },
    });
  }
  tokenClient.requestAccessToken({ prompt: "select_account" });
};

async function flushDirtyKeys(notify = false) {
  if (!currentUser || !fb || !dirtyKeys.size) return;
  const meta = loadMeta();
  const keysPatch = {};
  const now = Date.now();
  dirtyKeys.forEach(k => {
    keysPatch[k] = { v: localStorage.getItem(k), t: meta.ts[k] || now };
  });
  dirtyKeys.clear();
  try {
    const { doc, setDoc } = fb.fsMod;
    await setDoc(doc(fb.db, "users", currentUser.uid), { keys: keysPatch, updatedAt: now }, { merge: true });
    renderSyncUI(currentUser, "✓ 방금 설정 저장됨");
    if (notify && window.showToast) window.showToast("✓ 현재 설정을 계정에 저장했습니다.");
  } catch (e) {
    console.error(e);
    renderSyncUI(currentUser, "저장 실패 (Firestore 보안 규칙 확인)");
  }
}

window.onLocalSyncChange = (k) => {
  if (isApplying || !SYNC_KEYS.includes(k)) return;
  const meta = loadMeta();
  meta.ts[k] = Date.now();
  saveMeta(meta);
  if (!currentUser) return;
  dirtyKeys.add(k);
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => flushDirtyKeys(false), 350);
};

function startRealtimeSync(user) {
  if (!fb) return;
  if (unsubSnap) { unsubSnap(); unsubSnap = null; }
  snapReady = false;
  renderSyncUI(user, "저장된 설정 확인 중...");

  const { doc, onSnapshot } = fb.fsMod;
  const userRef = doc(fb.db, "users", user.uid);
  unsubSnap = onSnapshot(userRef, async (snap) => {
    if (snap.metadata.hasPendingWrites) return;
    const meta = loadMeta();
    const cloudKeys = snap.exists() ? parseCloudKeys(snap.data()) : {};
    const now = Date.now();
    let localChanged = false;

    if (!snapReady) {
      snapReady = true;
      const isFreshDevice = meta.uid !== user.uid;

      if (!snap.exists()) {
        SYNC_KEYS.forEach(k => {
          if (localStorage.getItem(k) !== null) { meta.ts[k] = now; dirtyKeys.add(k); }
        });
      } else if (isFreshDevice) {
        isApplying = true;
        SYNC_KEYS.forEach(k => {
          const cEntry = cloudKeys[k];
          const cVal = cEntry ? cEntry.v : null;
          const cTs = cEntry ? Number(cEntry.t || now) : 0;
          const lVal = localStorage.getItem(k);
          const merged = mergeKeyValue(k, lVal, cVal);
          if (merged !== null && merged !== lVal) {
            localStorage.setItem(k, merged);
            localChanged = true;
          }
          if (merged !== null && merged !== cVal) {
            meta.ts[k] = now;
            dirtyKeys.add(k);
          } else if (cTs) {
            meta.ts[k] = cTs;
          }
        });
        isApplying = false;
      } else {
        isApplying = true;
        SYNC_KEYS.forEach(k => {
          const cEntry = cloudKeys[k];
          const cTs = cEntry ? Number(cEntry.t || 0) : 0;
          const lTs = Number(meta.ts[k] || 0);
          const lVal = localStorage.getItem(k);
          if (cEntry && cTs > lTs) {
            if (cEntry.v !== lVal) {
              if (cEntry.v === null) localStorage.removeItem(k);
              else localStorage.setItem(k, cEntry.v);
              localChanged = true;
            }
            meta.ts[k] = cTs;
          } else if (lTs > cTs && lVal !== null) {
            dirtyKeys.add(k);
          }
        });
        isApplying = false;
      }

      meta.uid = user.uid;
      saveMeta(meta);
      if (localChanged && window.reloadStateFromStorage) window.reloadStateFromStorage();
      if (dirtyKeys.size) await flushDirtyKeys(false);
      else renderSyncUI(user, "✓ 내 설정 자동 저장 중");
      return;
    }

    isApplying = true;
    SYNC_KEYS.forEach(k => {
      const cEntry = cloudKeys[k];
      if (!cEntry) return;
      const cTs = Number(cEntry.t || 0);
      if (cTs > Number(meta.ts[k] || 0)) {
        const cur = localStorage.getItem(k);
        if (cur !== cEntry.v) {
          if (cEntry.v === null) localStorage.removeItem(k);
          else localStorage.setItem(k, cEntry.v);
          localChanged = true;
        }
        meta.ts[k] = cTs;
      }
    });
    isApplying = false;
    saveMeta(meta);

    if (localChanged) {
      if (window.reloadStateFromStorage) window.reloadStateFromStorage();
      renderSyncUI(user, "✓ 다른 기기 변경사항 반영됨");
      if (window.showToast) window.showToast("✓ 다른 기기에서 바뀐 설정이 반영되었습니다.");
    }
  }, (err) => {
    console.error(err);
    renderSyncUI(user, "연결 오류 (Firestore 보안 규칙 확인)");
  });
}

window.cloudLogout = async () => {
  if (!fb || !confirm("로그아웃할까요? (이 기기의 설정은 유지됩니다)")) return;
  if (unsubSnap) { unsubSnap(); unsubSnap = null; }
  await fb.authMod.signOut(fb.auth);
  localStorage.removeItem(META_KEY);
  if (window.showToast) window.showToast("로그아웃되었습니다.");
};

window.cloudForcePull = async () => {
  if (!currentUser || !fb) return;
  const { doc, getDoc } = fb.fsMod;
  const snap = await getDoc(doc(fb.db, "users", currentUser.uid));
  if (!snap.exists()) { if (window.showToast) window.showToast("저장된 설정이 없습니다."); return; }
  const cloudKeys = parseCloudKeys(snap.data());
  const meta = loadMeta();
  isApplying = true;
  SYNC_KEYS.forEach(k => {
    const c = cloudKeys[k];
    if (c && c.v !== null && c.v !== undefined) {
      localStorage.setItem(k, c.v);
      meta.ts[k] = Number(c.t || Date.now());
    }
  });
  isApplying = false;
  meta.uid = currentUser.uid;
  saveMeta(meta);
  if (window.reloadStateFromStorage) window.reloadStateFromStorage();
  renderSyncUI(currentUser, "📥 저장된 설정 불러옴");
  if (window.showToast) window.showToast("✓ 저장된 설정을 불러왔습니다.");
};

window.cloudForcePush = () => {
  if (!currentUser) return;
  const meta = loadMeta(), now = Date.now();
  SYNC_KEYS.forEach(k => {
    if (localStorage.getItem(k) !== null) { meta.ts[k] = now; dirtyKeys.add(k); }
  });
  saveMeta(meta);
  flushDirtyKeys(true);
};

// 초기 구동: 로그인 세션이 있을 때만 Firebase 즉시 로드, 시크릿모드/비회원은 0초 버튼 유지
renderSyncUI(null);
if (hasSavedAuthSession()) {
  ensureFirebase();
}
