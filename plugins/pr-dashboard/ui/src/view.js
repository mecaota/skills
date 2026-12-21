// 画面の設定の保存と、一覧に含めるPRの決定。DOM に触らないので、単体でテストできる

// localStorage が使えない、または中身が壊れているときは、既定値で動かす
export function loadSetting(key, valid, fallback) {
  try {
    const value = JSON.parse(localStorage.getItem(`pr-dashboard.${key}`));
    return valid(value) ? value : fallback;
  } catch {
    return fallback;
  }
}

export function saveSetting(key, value) {
  try {
    localStorage.setItem(`pr-dashboard.${key}`, JSON.stringify(value));
  } catch {
    // 保存できなくても、画面を開いている間は効く
  }
}

export const ownerOf = (pr) => pr.repo.split("/")[0];

// 一覧に含めるPR(shown)と、dependencies の除外で隠したPR(excluded)に分ける。
// 送信していない自分のレビューがあるPR(pending)は、送信し忘れに気づけるように、隠さない。
// owner が空なら、すべてのOrganizationを含める
export function splitScope(prs, owner, hideDependencies) {
  const owned = prs.filter((p) => !owner || ownerOf(p) === owner);
  const hidden = (p) => hideDependencies && p.dependencies && !p.pending;
  return { shown: owned.filter((p) => !hidden(p)), excluded: owned.filter(hidden) };
}

// Organizationの選択肢([Organization, 件数])。選択中のOrganizationは、PRがなくなっても残す
export function ownerChoices(prs, owner, hideDependencies) {
  const names = new Set(prs.map(ownerOf));
  if (owner) names.add(owner);
  const sorted = [...names].sort((a, b) => a.localeCompare(b, "en", { sensitivity: "base" }));
  return ["", ...sorted].map((name) => [name, splitScope(prs, name, hideDependencies).shown.length]);
}

// open のPRの、区分ごとの絞り込み([キー, 名前, 判定])。turns は model.js の TURNS。
// 状態の絞り込みにも同じキー(approved)があるので、lane: を付けて分ける
export function laneFilters(turns) {
  return turns.filter(([turn]) => turn !== "merged").flatMap(([, , lanes]) => lanes)
    .map(([key, name]) => [`lane:${key}`, name, (p) => p.lane === key]);
}

const RECENT_MS = 60000;   // 読み込み直している間に届いた通知を、拾うための幅
const OLD_MS = 600000;     // 止まっていた画面が動き出したときに、これより古い通知は出さない

// まだ出していない通知。seen は出し終えた通知の id、opened は画面を開いた時刻。
// id は通知の時刻なので、画面を開くよりずっと前の通知は除ける
export function freshAlerts(alerts, seen, opened, now) {
  return alerts.filter((a) => a.id > Math.max(seen, opened - RECENT_MS, now - OLD_MS));
}

// 通知をオンにできなかった理由。permission は Notification.permission(なければ unsupported)
export function notifyProblem(permission, origin) {
  if (permission === "unsupported") return "このブラウザは通知に対応していません。Chromeなどで開いてください。";
  if (permission === "denied") return `通知がブロックされています。ブラウザの設定で、${origin} の通知を許可してから、もう一度「通知」を押してください。`;
  if (permission === "default") return "通知がまだ許可されていません。「通知」を押し、ブラウザの確認で許可してください。";
  return "";
}
