import { initializeApp } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-app.js";
import { initializeAuth, browserLocalPersistence, GoogleAuthProvider, signInWithCredential, signOut, onAuthStateChanged } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js";
import { getFirestore, doc, setDoc, getDoc, onSnapshot } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-firestore.js";


const firebaseConfig = {
  apiKey: "AIzaSyA--dj4zNbPMGMOs8gAA9vujJwGIn1fp-4",
  authDomain: "trending-sync-679e9.firebaseapp.com",
  projectId: "trending-sync-679e9",
  storageBucket: "trending-sync-679e9.firebasestorage.app",
  messagingSenderId: "67454833200",
  appId: "1:67454833200:web:15fc2cbb0961c5700793f5
};

const GOOGLE_CLIENT_ID = "238173122820-4083dh5jlbdddcklcerse4cgfu2fcije.apps.googleusercontent.com";

const SYNC_KEYS = [
  "yt_hide_v2", "yt_save_v2", "yt_seen_v2", "yt_cat_v4",
  "yt_kw_v1", "yt_preset_v1", "yt_fav_v1", "yt_note_v1",
  "yt_theme_v1", "yt_font_v1", "yt_hist_v1"
];
const SET_KEYS = new Set(["yt_hide_v2", "yt_save_v2", "yt_seen_v2", "yt_fav_v1", "yt_kw_v1"]);
const META_KEY = "yt_sync_meta_v2";

let auth = null, db = null, currentUser = null, unsubSnap = null;
let isApplying = false, snapReady = false, saveTimer = null;
const dirtyKeys = new Set();

const escTxt = s => String(s || "").replace(/[&<>"']/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));

function loadMeta() {
  try {
    const m = JSON.parse(localStorage.getItem(META_KEY));
    if (m && typeof m === "object" && m.ts) return m;
  } catch {}
  return { uid: "", ts: {} };
}
function saveMeta(m) { localStorage.setItem(META_KEY, JSON.stringify(m)); }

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
    if (k === "yt_note_v1") {
      return JSON.stringify({ ...JSON.parse(localV), ...JSON.parse(cloudV) });
    }
    if (k === "yt_preset_v1") {
      const cArr = JSON.parse(cloudV), lArr = JSON.parse(localV);
      const map = new Map();
      lArr.forEach(p => map.set(p.name, p));
      cArr.forEach(p => map.set(p.name, p));
      return JSON.stringify([...map.values()]);
    }
  } catch {}
  return cloudV;
}

async function handleGisCredential(res) {
  if (!res || !res.credential || !auth) return;
  renderSyncUI(null, "구글 계정 연결 중...");
  try {
    const cred = GoogleAuthProvider.credential(res.credential);
    await signInWithCredential(auth, cred);
  } catch (e) {
    console.error(e);
    alert("구글 로그인 실패: " + e.message);
    renderSyncUI(null);
  }
}

function mountGoogleBtn() {
  const el = document.getElementById("gSignInBtn");
  if (!el) return;
  if (!window.google || !window.google.accounts || !window.google.accounts.id) {
    setTimeout(mountGoogleBtn, 250);
    return;
  }
  window.google.accounts.id.initialize({
    client_id: GOOGLE_CLIENT_ID,
    callback: handleGisCredential,
    ux_mode: "popup",
  });
  el.innerHTML = "";
  window.google.accounts.id.renderButton(el, {
    type: "standard", theme: "filled_black", size: "large",
    text: "signin_with", shape: "pill", width: 280,
  });
}

function renderSyncUI(user, statusText = "") {
  const box = document.getElementById("cloudSyncBox");
  const mgrBtn = document.getElementById("mgrBtn");
  if (mgrBtn) mgrBtn.classList.toggle("on", !!user);
  if (!box) return;

  if (!auth) {
    box.innerHTML = `<div class="sec-sub" style="margin:0">docs/sync.js 상단에 본인 firebaseConfig 값을 입력해 주세요.</div>`;
    return;
  }
  if (!user) {
    box.innerHTML = `
      <div class="sec-sub">${escTxt(statusText || "로그인하면 폰·태블릿·시크릿모드 간 숨김 채널·저장함·설정이 실시간 자동 동기화됩니다.")}</div>
      <div id="gSignInBtn" style="display:flex;justify-content:center;min-height:42px"></div>`;
    mountGoogleBtn();
  } else {
    box.innerHTML = `
      <div class="item-row" style="margin-bottom:8px">
        <span>✅ ${escTxt(user.email || user.displayName)}</span>
        <button class="sm-btn danger" onclick="cloudLogout()">로그아웃</button>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
        <span class="sec-sub" style="margin:0">${escTxt(statusText || "⚡ 실시간 동기화 연결됨")}</span>
        <div style="display:flex;gap:5px">
          <button class="sm-btn" onclick="cloudForcePull()">📥 덮어받기</button>
          <button class="sm-btn pri" onclick="cloudForcePush()">📤 지금 저장</button>
        </div>
      </div>`;
  }
}

async function flushDirtyKeys(notify = false) {
  if (!currentUser || !db || !dirtyKeys.size) return;
  const meta = loadMeta();
  const keysPatch = {};
  const now = Date.now();
  dirtyKeys.forEach(k => {
    const val = localStorage.getItem(k);
    const t = meta.ts[k] || now;
    keysPatch[k] = { v: val, t };
  });
  dirtyKeys.clear();
  try {
    await setDoc(doc(db, "users", currentUser.uid), { keys: keysPatch, updatedAt: now }, { merge: true });
    renderSyncUI(currentUser, "☁️ 방금 클라우드에 동기화됨");
    if (notify && window.showToast) window.showToast("☁️ 현재 기기 설정을 클라우드에 저장했습니다.");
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
  if (unsubSnap) { unsubSnap(); unsubSnap = null; }
  snapReady = false;
  renderSyncUI(user, "클라우드와 실시간 연결 중...");

  const userRef = doc(db, "users", user.uid);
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
      else renderSyncUI(user, "⚡ 실시간 동기화 연결됨");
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
      renderSyncUI(user, "⚡ 다른 기기 변경사항 반영됨");
      if (window.showToast) window.showToast("☁️ 다른 기기의 변경사항이 동기화되었습니다.");
    }
  }, (err) => {
    console.error(err);
    renderSyncUI(user, "실시간 연결 오류 (Firestore 보안 규칙 확인)");
  });
}

window.cloudLogout = async () => {
  if (!auth || !confirm("로그아웃할까요? (이 기기의 설정은 유지됩니다)")) return;
  if (unsubSnap) { unsubSnap(); unsubSnap = null; }
  await signOut(auth);
  localStorage.removeItem(META_KEY);
  if (window.showToast) window.showToast("로그아웃되었습니다.");
};

window.cloudForcePull = async () => {
  if (!currentUser || !db) return;
  const snap = await getDoc(doc(db, "users", currentUser.uid));
  if (!snap.exists()) { if (window.showToast) window.showToast("클라우드에 저장된 데이터가 없습니다."); return; }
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
  renderSyncUI(currentUser, "📥 클라우드에서 불러옴");
  if (window.showToast) window.showToast("☁️ 클라우드 설정을 불러왔습니다.");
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

if (firebaseConfig.apiKey && !firebaseConfig.apiKey.includes("여기에")) {
  const app = initializeApp(firebaseConfig);
  auth = initializeAuth(app, { persistence: browserLocalPersistence });
  db = getFirestore(app);
  onAuthStateChanged(auth, user => {
    currentUser = user;
    if (user) startRealtimeSync(user);
    else {
      if (unsubSnap) { unsubSnap(); unsubSnap = null; }
      renderSyncUI(null);
    }
  });
} else {
  renderSyncUI(null);
}
