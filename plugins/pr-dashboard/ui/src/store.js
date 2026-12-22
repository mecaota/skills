// 画面の状態と、サーバーとのやり取り。表示は app.jsx が受け持つ
import { useSyncExternalStore } from "react";
import { flushSync } from "react-dom";
import { freshAlerts, loadSetting, saveSetting } from "./view.js";

const POLL_MS = 15000;
const isBoolean = (v) => typeof v === "boolean";

let state = {
  data: null,
  relation: "all",
  filters: { states: [], lanes: [] },   // グループ(FILTER_GROUPS のキー)ごとに選んだ絞り込み。空なら、絞り込まない
  search: "",
  expanded: [],   // 全件を表示している区分
  folded: loadSetting("folded", Array.isArray, []),   // 畳んでいるまとまり(TURNS のキー)
  owner: loadSetting("owner", (v) => typeof v === "string", ""),   // 空なら、すべて
  hideDependencies: loadSetting("hide-dependencies", isBoolean, true),
  connectionLost: false,
  actionError: "",
  notify: loadSetting("notify", isBoolean, false),
  notifyTried: false,   // この画面で、通知をオンにしようとしたか
};
let alertsSeen = 0;     // localStorage が使えないときも、同じ通知を繰り返さないため
const openedAt = Date.now();

const listeners = new Set();
const subscribe = (listener) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};
export const useDashboard = () => useSyncExternalStore(subscribe, () => state);

// 変更がなくても呼ぶと描き直す(「n分前」を進めるため)
function set(patch) {
  state = { ...state, ...patch };
  listeners.forEach((listener) => listener());
}

const toggled = (keys, key) => (keys.includes(key) ? keys.filter((k) => k !== key) : [...keys, key]);

export const setRelation = (relation) => set({ relation });
export const toggleFilter = (group, key) => set({ filters: { ...state.filters, [group]: toggled(state.filters[group], key) } });
export const clearFilter = (group) => set({ filters: { ...state.filters, [group]: [] } });
export const setSearch = (search) => set({ search });
export const toggleLane = (key) => set({ expanded: toggled(state.expanded, key) });

export function toggleTurn(turn) {
  set({ folded: toggled(state.folded, turn) });
  saveSetting("folded", state.folded);
}

export function setOwner(owner) {
  set({ owner });
  saveSetting("owner", owner);
}

export function setHideDependencies(hideDependencies) {
  set({ hideDependencies });
  saveSetting("hide-dependencies", hideDependencies);
}

// ------------------------------------------------------------ 通知

export const permission = () => ("Notification" in window ? Notification.permission : "unsupported");
export const notifying = ({ notify } = state) => notify && permission() === "granted";

export async function toggleNotify() {
  const turnOn = !notifying();
  const warned = state.notifyTried && permission() !== "granted";
  if (turnOn && permission() !== "unsupported") await Notification.requestPermission();
  const notify = turnOn && permission() === "granted";
  const notifyTried = turnOn && !warned;   // 警告が出ているときに押したら、警告を消す
  saveSetting("notify", notify);
  flushSync(() => set({ notify, notifyTried }));
  // ボタンは固定されているが、理由を出す帯は固定されていない
  if (notifyTried && !notify) document.getElementById("notice")?.scrollIntoView({ block: "center" });
}

function showAlert({ id, title, body, url }) {
  const alert = new Notification(title, { body, tag: `pr-dashboard-${id}` });
  alert.onclick = (event) => {
    event.preventDefault();
    alert.close();
    if (url) window.open(url, "_blank", "noopener");
    else window.focus();
  };
}

// 画面が複数開いていても、どれか1つだけが出すよう、出し終えた id を共有する。
// オフの間に届いた通知も、出し終えたことにする(オンにしたときに、まとめて出さないため)
async function announce(alerts) {
  // ロックを持つ画面が凍結していたら、あきらめて次の機会に出す
  const signal = AbortSignal.timeout(3000);
  await navigator.locks.request("pr-dashboard.alerts", { signal }, () => {
    const seen = Math.max(alertsSeen, loadSetting("alerts-seen", Number.isFinite, 0));
    const fresh = freshAlerts(alerts, seen, openedAt, Date.now());
    if (!fresh.length) return;
    alertsSeen = fresh[fresh.length - 1].id;
    saveSetting("alerts-seen", alertsSeen);
    if (notifying()) fresh.forEach(showAlert);
  });
}

// ------------------------------------------------------------ サーバー

// 内容の変わらないPRは前のオブジェクトを使い回し、その行を描き直さない
function reuse(prs, before) {
  if (!prs || !before) return prs;
  const known = new Map(before.map((p) => [p.url, p]));
  return prs.map((p) => {
    const old = known.get(p.url);
    return old && JSON.stringify(old) === JSON.stringify(p) ? old : p;
  });
}

async function load(query) {
  try {
    const res = await fetch(`/api/prs${query}`,
      { headers: { "X-PR-Dashboard": "1" } });
    if (!res.ok) throw new Error(String(res.status));
    const next = await res.json();
    if (state.data && state.data.version !== next.version) return location.reload();   // 新しい版に替わった
    await announce(next.alerts || []).catch(() => {});   // 通知を出せなくても、一覧は動かす
    next.prs = reuse(next.prs, state.data && state.data.prs);
    set({ data: next, connectionLost: false });
  } catch {
    set({ connectionLost: true });
  }
}

let timer = 0;
async function poll(query = "") {
  clearTimeout(timer);
  await load(query);
  clearTimeout(timer);
  const { data, connectionLost } = state;
  const wait = data && (data.refreshing || data.scanning) && !connectionLost ? 1000 : POLL_MS;
  timer = setTimeout(() => poll(), wait);
}

export const isBusy = ({ data, connectionLost } = state) => Boolean(data && data.refreshing && !connectionLost);

export function refresh() {
  if (!isBusy()) poll("?force=1");
}

export async function openSession(id) {
  try {
    const res = await fetch(`/api/sessions/${id}/open`,
      { method: "POST", headers: { "X-PR-Dashboard": "1" } });
    set({ actionError: res.ok ? "" : "セッションを開けませんでした。Claudeデスクトップアプリを確認してください。" });
  } catch {
    set({ actionError: "セッションを開けませんでした。" });
  }
}

export function start() {
  window.addEventListener("storage", (event) => {   // 別の画面で切り替えた
    if (event.key === "pr-dashboard.notify") set({ notify: loadSetting("notify", isBoolean, false) });
  });
  // 画面に戻ってきたら、取得を頼む。ブラウザでの自分の操作は、ほかに知る方法がないため。
  // 続けて頼んでも、取得するかどうかは、サーバーが前回の取得からの時間で決める
  const comeBack = () => { if (!document.hidden) poll("?back=1"); };
  document.addEventListener("visibilitychange", comeBack);
  window.addEventListener("focus", comeBack);
  poll(document.hidden ? "" : "?back=1");
}
