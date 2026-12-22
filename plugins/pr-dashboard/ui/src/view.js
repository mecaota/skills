// 画面の設定の保存と、一覧に含めるPRの決定、レビュー列のバッジと絞り込みの判定。DOM に触らないので、単体でテストできる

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

export const isMine = (pr) => pr.relations.includes("author");
export const isDecided = (pr) => ["approved", "changes_requested"].includes(pr.review);

// open のPRの「レビュー」列に出るバッジ([キー, 文言])。状態の絞り込みも、この文言と順序で並べる。
// my_ は自分のレビュー、review_required から none までは全体のレビュー(サーバーの review_state() の値)
export const REVIEW_BADGES = [
  ["pending", "submit待ち"],
  ["my_requested", "要レビュー"],
  ["my_approved", "自分は承認済み"],
  ["my_changes_requested", "自分が変更依頼"],
  ["my_commented", "自分はコメント済み"],
  ["my_dismissed", "自分のレビューは取消"],
  ["no_reviewer", "レビュアー未設定"],
  ["others_review", "他の人のレビュー待ち"],
  ["approval", "承認待ち"],
  ["review_required", "レビュー待ち"],
  ["changes_requested", "変更依頼あり"],
  ["approved", "承認済み"],
  ["commented", "コメントのみ"],
  ["none", "レビューなし"],
  ["conflict", "コンフリクト"],
];

// open のPRの「レビュー」列に出すバッジ([キー, 次に動く人])を、出す順に返す。表示と状態の絞り込みの両方に使う
export function reviewBadges(pr) {
  const mine = pr.my_review?.state;
  const badges = [];
  if (pr.pending) badges.push(["pending", "me"]);
  // 依頼されたレビューが下書きにあれば、次にすることは送信
  if (mine && !(pr.pending && mine === "requested")) badges.push([`my_${mine}`, pr.tones.my_review]);
  let overall = pr.review;
  if (isMine(pr) && !isDecided(pr)) {
    if (!pr.has_reviewer) overall = "no_reviewer";
    else if (pr.requested) overall = "others_review";
    else if (pr.review === "review_required") overall = "approval";
  }
  // 自分のレビューの状況と重なる全体の状態は、省く
  const same = mine && (pr.review === "none" || (mine === "commented" && pr.review === "commented")
    || (mine === "requested" && pr.review === "review_required"));
  if (!same) badges.push([overall, pr.tones.review]);
  if (pr.conflict) badges.push(["conflict", pr.tones.conflict]);
  return badges;
}

// 「レビュー」列のバッジごとの絞り込み([キー, 名前, 判定])。マージ済みのPRは含めない
export const badgeFilters = () => REVIEW_BADGES.map(([key, text]) => (
  [key, text, (p) => !p.merged_at && reviewBadges(p).some(([badge]) => badge === key)]));

// open のPRの、区分ごとの絞り込み([キー, 名前, 判定])。turns は model.js の TURNS。
// 状態の絞り込みにも同じキー(approved など)があるので、lane: を付けて分ける
export function laneFilters(turns) {
  return turns.filter(([turn]) => turn !== "merged").flatMap(([, , lanes]) => lanes)
    .map(([key, name]) => [`lane:${key}`, name, (p) => p.lane === key]);
}

// Notion のページなら、開いてよい URL を返す。サーバーでも確かめているが、ほかのサイトを決して開かないようにする
export function notionHref(url) {
  return /^https:\/\/(app\.notion\.com|www\.notion\.so)\//.test(url) ? url : undefined;
}

// 状態と区分の絞り込みを合わせた判定。groups は model.js の FILTER_GROUPS、chosen はグループごとに選んだキーの配列。
// 同じグループの中では、選んだどれかに当てはまればよい。グループの間では、すべてに当てはまる。何も選んでいないグループは、絞り込まない。
// skip に指定したグループは、判定に使わない(そのグループのボタンの件数を数えるため)
export function filterMatch(groups, chosen, skip) {
  const tests = groups.filter(([group]) => group !== skip && chosen[group]?.length)
    .map(([group, , filters]) => filters.filter(([key]) => chosen[group].includes(key)).map(([, , match]) => match));
  return (p) => tests.every((matches) => matches.some((match) => match(p)));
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
