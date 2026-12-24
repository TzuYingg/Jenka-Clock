// 測試用的假 Firebase（只給 test_clock.py 用，正式網站不會載入）
// 資料存在這台瀏覽器的 localStorage，重新整理還在；可以模擬斷線：window.__mock.offline(true/false)
(function () {
  const LS = k => { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } };
  const SV = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
  const store = LS('__mock_store') || {};
  const listeners = [];
  let offline = !!LS('__mock_offline');
  let pending = [];                       // 斷線時還沒送出的寫入（跟真的 Firebase 一樣，重新整理就不見）
  const save = () => SV('__mock_store', store);
  const get = p => p.split('/').filter(Boolean).reduce((o, k) => o == null ? undefined : o[k], store);
  const setP = (p, v) => {
    const ks = p.split('/').filter(Boolean); let o = store;
    for (let i = 0; i < ks.length - 1; i++) { if (typeof o[ks[i]] !== 'object' || o[ks[i]] === null) o[ks[i]] = {}; o = o[ks[i]]; }
    if (v === null || v === undefined) delete o[ks[ks.length - 1]]; else o[ks[ks.length - 1]] = JSON.parse(JSON.stringify(v));
  };
  const snapOf = p => {
    const v = p.startsWith('.info/serverTimeOffset') ? 0 : p.startsWith('.info/connected') ? !offline : get(p);
    return { val: () => v === undefined ? null : JSON.parse(JSON.stringify(v)), exists: () => v !== undefined && v !== null };
  };
  const fire = () => listeners.forEach(l => l.cb(snapOf(l.path)));
  const filt = (s, q) => {
    if (!q) return s; let v = s.val();
    if (v && typeof v === 'object') {
      let ks = Object.keys(v).sort();
      if (q.sa) ks = ks.filter(k => k >= q.sa); if (q.ea) ks = ks.filter(k => k <= q.ea); if (q.lim) ks = ks.slice(-q.lim);
      const o = {}; ks.forEach(k => o[k] = v[k]); v = ks.length ? o : null;
    }
    return { val: () => v, exists: () => v != null };
  };
  const ts = v => { if (v && typeof v === 'object') for (const k in v) { if (v[k] && typeof v[k] === 'object' && v[k]['.sv']) v[k] = Date.now(); } return v; };
  const write = fn => {
    if (offline) return new Promise(ok => pending.push(() => { fn(); ok(); }));
    fn(); save(); setTimeout(fire, 0); return Promise.resolve();
  };
  const ref = (p, q) => ({
    orderByKey() { return ref(p, Object.assign({}, q)); },
    startAt(x) { return ref(p, Object.assign({}, q, { sa: x })); },
    endAt(x) { return ref(p, Object.assign({}, q, { ea: x })); },
    limitToLast(n) { return ref(p, Object.assign({}, q, { lim: n })); },
    on(ev, cb) { const l = { path: p, cb: s => cb(filt(s, q)) }; listeners.push(l); setTimeout(() => l.cb(snapOf(p)), 0); },
    off() { for (let i = listeners.length - 1; i >= 0; i--) if (listeners[i].path === p) listeners.splice(i, 1); },
    once() { return offline ? new Promise(() => {}) : Promise.resolve(filt(snapOf(p), q)); },
    set(v) { v = ts(v); return write(() => setP(p, v)); },
    update(o) { return write(() => { for (const k in o) setP(p + '/' + k, o[k]); }); }
  });
  function mkAuth(name) {
    const users = LS('__mock_users') || {};
    const mkUser = e => { const u = { uid: 'u' + e, email: e, emailVerified: !!LS('__mock_verified'), sendEmailVerification() { return Promise.resolve(); }, reload() { u.emailVerified = !!LS('__mock_verified'); return Promise.resolve(); }, getIdToken() { return Promise.resolve('t'); } }; return u; };
    const a = {
      currentUser: null, cbs: [],
      onAuthStateChanged(cb) { this.cbs.push(cb); setTimeout(() => cb(this.currentUser), 0); },
      _emit() { this.cbs.forEach(cb => cb(this.currentUser)); },
      signInAnonymously() { let uid = LS('__mock_anon_' + name); if (!uid) { uid = 'anon' + Math.random().toString(36).slice(2, 10); SV('__mock_anon_' + name, uid); } this.currentUser = { uid }; setTimeout(() => this._emit(), 0); return Promise.resolve(); },
      createUserWithEmailAndPassword(e, p) { users[e] = p; SV('__mock_users', users); this.currentUser = mkUser(e); setTimeout(() => this._emit(), 0); return Promise.resolve({ user: this.currentUser }); },
      signInWithEmailAndPassword(e, p) { if (users[e] !== p) return Promise.reject({ code: 'auth/invalid-credential' }); this.currentUser = mkUser(e); setTimeout(() => this._emit(), 0); return Promise.resolve({ user: this.currentUser }); },
      signOut() { this.currentUser = null; setTimeout(() => this._emit(), 0); return Promise.resolve(); },
      sendPasswordResetEmail() { return Promise.resolve(); }
    };
    return a;
  }
  const apps = {};
  window.firebase = {
    initializeApp(cfg, name) { name = name || '[DEFAULT]'; const auth = mkAuth(name); apps[name] = { database: () => ({ ref: p => ref(p) }), auth: () => auth }; return apps[name]; },
    database: { ServerValue: { TIMESTAMP: { '.sv': 'timestamp' } } }
  };
  window.__mock = {
    store,
    offline(v) { offline = !!v; SV('__mock_offline', offline); if (!offline) { const q = pending; pending = []; q.forEach(f => f()); save(); } setTimeout(fire, 0); },
    verify() { SV('__mock_verified', true); },
    pendingCount: () => pending.length
  };
})();
