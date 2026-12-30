import { initializeApp } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-app.js";
import { getAuth, GoogleAuthProvider, signInWithPopup, signOut, onAuthStateChanged } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js";
import { getFirestore, doc, getDoc, setDoc } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-firestore.js";

// ★ 아래 중괄호 안을 Firebase 콘솔에서 복사한 본인 설정값으로 교체하세요 ★
const firebaseConfig = {
  apiKey: "AIzaSyA--dj4zNbPMGMOs8gAA9vujJwGIn1fp-4",
  authDomain: "trending-sync-679e9.firebaseapp.com",
  projectId: "trending-sync-679e9",
  storageBucket: "trending-sync-679e9.firebasestorage.app",
  messagingSenderId: "67454833200",
  appId: "1:67454833200:web:15fc2cbb0961c5700793f5"
};

const SYNC_KEYS = [
  "yt_hide_v2", "yt_save_v2", "yt_seen_v2", "yt_cat_v4",
  "yt_kw_v1", "yt_preset_v1", "yt_fav_v1", "yt_note_v1",
  "yt_theme_v1", "yt_font_v1", "yt_hist_v1"
];
const TS_KEY = "yt_sync_ts_v1";

const origSet = Storage.prototype.setItem;
const origRem = Storage.prototype.removeItem;

let auth = null, db = null, currentUser = null;
let isApplying = false, saveTimer = null;

function escTxt(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));
}

function collectLocal() {
  const data = {};
  SYNC_KEYS.forEach(k => {
    const v = localStorage.getItem(k);
    if (v !== null) data[k] = v;
  });
  return data;
}

function renderSyncUI(user, statusText = "") {
  const box = document.getElementById("cloudSyncBox");
  const mgrBtn = document.getElementById("mgrBtn");
  if (mgrBtn) mgrBtn.classList.toggle("on", !!user);
  if (!box) return;

  if (!auth) {
    box.innerHTML = `<div class="sec-sub" style="margin:0">docs/sync.js 상단에 Firebase 설정값을 입력하면 구글 동기화가 활성화됩니다.</div>`;
    return;
  }
  if (!user) {
    box.innerHTML = `
      <div class="sec-sub">비회원으로도 모든 기능을 쓸 수 있습니다. 시크릿모드나 폰·태블릿 간 자동 동기화가 필요할 때만 로그인하세요.</div>
      <button class="sm-btn pri" style="width:100%;padding:9px;font-size:12.5px" onclick="cloudLogin()">G 구글 계정으로 동기화 시작</button>`;
  } else {
    box.innerHTML = `
      <div class="item-row" style="margin-bottom:8px">
        <span>✅ ${escTxt(user.email || user.displayName)}</span>
        <button class="sm-btn danger" onclick="cloudLogout()">로그아웃</button>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
        <span class="sec-sub" style="margin:0">${escTxt(statusText || "자동 동기화 켜짐")}</span>
        <div style="display:flex;gap:5px">
          <button class="sm-btn" onclick="cloudForcePull()">📥 불러오기</button>
          <button class="sm-btn pri" onclick="cloudForcePush()">📤 지금 저장</button>
        </div>
      </div>`;
  }
}

async function pushToCloud(notify) {
  if (!currentUser || !db) return;
  try {
    const now = Date.now();
    await setDoc(doc(db, "users", currentUser.uid), { data: collectLocal(), updatedAt: now });
    origSet.call(localStorage, TS_KEY, String(now));
    renderSyncUI(currentUser, "방금 클라우드에 저장됨");
    if (notify && window.showToast) window.showToast("☁️ 클라우드에 저장했습니다.");
  } catch (e) {
    console.error(e);
    renderSyncUI(currentUser, "저장 실패 (Firestore 규칙 확인)");
  }
}

async function syncOnLogin(user, forcePull = false) {
  renderSyncUI(user, "클라우드 확인 중...");
  try {
    const snap = await getDoc(doc(db, "users", user.uid));
    const localTs = Number(localStorage.getItem(TS_KEY) || "0");

    if (!snap.exists()) {
      await pushToCloud(false);
      renderSyncUI(user, "현재 기기 설정을 클라우드에 저장함");
      return;
    }

    const cloud = snap.data() || {};
    const cloudData = cloud.data || {};
    const cloudTs = Number(cloud.updatedAt || "0");

    if (forcePull || localTs === 0 || cloudTs > localTs) {
      isApplying = true;
      let changed = false;
      SYNC_KEYS.forEach(k => {
        const cur = localStorage.getItem(k);
        const nxt = Object.prototype.hasOwnProperty.call(cloudData, k) ? cloudData[k] : null;
        if (cur !== nxt) {
          if (nxt === null) origRem.call(localStorage, k);
          else origSet.call(localStorage, k, nxt);
          changed = true;
        }
      });
      origSet.call(localStorage, TS_KEY, String(cloudTs || Date.now()));
      isApplying = false;

      if (changed && !sessionStorage.getItem("yt_sync_reloaded")) {
        sessionStorage.setItem("yt_sync_reloaded", "1");
        location.reload();
        return;
      }
      sessionStorage.removeItem("yt_sync_reloaded");
      renderSyncUI(user, "클라우드와 최신 동기화됨");
      if (forcePull && window.showToast) window.showToast("☁️ 이미 최신 상태입니다.");
    } else if (localTs > cloudTs) {
      await pushToCloud(false);
    } else {
      renderSyncUI(user, "최신 상태 유지 중");
    }
  } catch (e) {
    console.error(e);
    renderSyncUI(user, "동기화 오류 (보안 규칙 확인 필요)");
  }
}

function schedulePush() {
  if (!currentUser || isApplying) return;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => pushToCloud(false), 700);
}

Storage.prototype.setItem = function (k, v) {
  origSet.call(this, k, v);
  if (this === window.localStorage && !isApplying && SYNC_KEYS.includes(k)) {
    origSet.call(window.localStorage, TS_KEY, String(Date.now()));
    schedulePush();
  }
};

Storage.prototype.removeItem = function (k) {
  origRem.call(this, k);
  if (this === window.localStorage && !isApplying && SYNC_KEYS.includes(k)) {
    origSet.call(window.localStorage, TS_KEY, String(Date.now()));
    schedulePush();
  }
};

window.cloudLogin = async () => {
  if (!auth) return;
  try {
    sessionStorage.removeItem("yt_sync_reloaded");
    const provider = new GoogleAuthProvider();
    provider.setCustomParameters({ prompt: "select_account" });
    await signInWithPopup(auth, provider);
  } catch (e) {
    if (e.code === "auth/popup-closed-by-user") return;
    if (e.code === "auth/popup-blocked") alert("팝업이 차단되었습니다. 브라우저에서 팝업을 허용해 주세요.");
    else if (e.code === "auth/unauthorized-domain") alert("Firebase 승인된 도메인에 77rchi.github.io를 추가해 주세요.");
    else alert("로그인 오류: " + e.message);
  }
};

window.cloudLogout = async () => {
  if (!auth || !confirm("로그아웃할까요? (현재 기기에 남은 설정은 그대로 유지됩니다)")) return;
  await signOut(auth);
  origRem.call(localStorage, TS_KEY);
  if (window.showToast) window.showToast("로그아웃되었습니다.");
};

window.cloudForcePull = () => {
  if (!currentUser) return;
  sessionStorage.removeItem("yt_sync_reloaded");
  syncOnLogin(currentUser, true);
};

window.cloudForcePush = () => pushToCloud(true);

if (firebaseConfig.apiKey && !firebaseConfig.apiKey.includes("여기에")) {
  const app = initializeApp(firebaseConfig);
  auth = getAuth(app);
  db = getFirestore(app);
  onAuthStateChanged(auth, user => {
    currentUser = user;
    if (user) syncOnLogin(user, false);
    else renderSyncUI(null);
  });
} else {
  renderSyncUI(null);
}
