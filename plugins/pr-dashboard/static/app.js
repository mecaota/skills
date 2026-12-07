"use strict";
// PRのタイトルなど外部由来の文字列は、必ず textContent で入れる(innerHTML は使わない)

const POLL_MS = 15000;
const LANES = [
  ["fix", "対応が必要", "自分のPRのうち、変更依頼・CIの失敗・コンフリクトがあるもの"],
  ["review", "要レビュー", "自分がレビューを依頼されている、他の人のPR"],
  ["approved", "マージできそう", "自分のPRのうち、承認済みで、CIの失敗やコンフリクトがないもの"],
  ["waiting", "他の人のレビュー待ち", "自分のPRのうち、レビューを依頼しているもの"],
  ["idle", "レビュー依頼なし", "自分のPRのうち、レビューの依頼が残っていないもの"],
  ["assigned", "アサインされたPR", "自分がアサインされている、他の人のPR"],
  ["reviewed", "レビュー済み", "自分がレビューした、他の人のPR"],
  ["draft", "下書き", ""],
  ["stale", "しばらく更新なし", "30日以上更新がないPR"],
];
const LANE_LIMIT = 8;   // これより多い区分は、畳んで表示する
const RELATIONS = {
  author: "自分が作成",
  reviewer: "レビュー担当",
  assignee: "アサイン",
};
const REVIEW = {
  changes_requested: ["変更依頼あり", "bad"],
  approved: ["承認済み", "good"],
  review_required: ["レビュー待ち", "wait"],
  commented: ["コメントのみ", "wait"],
  none: ["レビューなし", "quiet"],
};
const MY_REVIEW = {
  requested: ["要レビュー", "mine"],
  approved: ["自分は承認済み", "good"],
  changes_requested: ["自分が変更依頼", "bad"],
  commented: ["自分はコメント済み", "quiet"],
  dismissed: ["自分のレビューは取消", "quiet"],
};
const CI = {
  success: ["成功", "good"],
  failure: ["失敗", "bad"],
  running: ["実行中", "wait"],
  none: ["なし", "quiet"],
  unknown: ["不明", "quiet"],
};
const RELATION_FILTERS = [
  ["all", "すべて", () => true],
  ...Object.entries(RELATIONS).map(([key, label]) => [key, label, (p) => p.relations.includes(key)]),
];
const isMine = (p) => p.relations.includes("author");
const awaitsMe = (p) => Boolean(p.my_review && p.my_review.state === "requested");
const FILTERS = [
  ["all", "すべての状態", () => true],
  ["mine", "要レビュー", awaitsMe],
  ["theirs", "他の人のレビュー待ち", (p) => isMine(p) && p.requested],
  ["changes", "変更依頼あり", (p) => p.review === "changes_requested"],
  ["approved", "承認済み", (p) => p.review === "approved"],
  ["ci", "CI失敗", (p) => p.ci.state === "failure"],
  ["conflict", "コンフリクト", (p) => p.conflict],
  ["unresolved", "未解決の指摘", (p) => p.unresolved > 0],
  ["session", "セッションあり", (p) => p.sessions.length > 0],
];

let data = null;
let relation = "all";
let filter = "all";
const expanded = new Set();
let lastBoard = "";
let connectionLost = false;
let actionError = "";
const $ = (id) => document.getElementById(id);

function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children.filter((c) => c !== null));
  return node;
}

function ago(ms) {
  const min = Math.max(0, Math.floor((Date.now() - ms) / 60000));
  if (min < 1) return "たった今";
  if (min < 60) return `${min}分前`;
  if (min < 60 * 24) return `${Math.floor(min / 60)}時間前`;
  const day = Math.floor(min / 1440);
  if (day < 30) return `${day}日前`;
  if (day < 365) return `${Math.floor(day / 30)}か月前`;
  return `${Math.floor(day / 365)}年前`;
}

function status(label, [text, tone], detail) {
  const badge = el("span", `status ${tone}`, text);
  return el("div", "cell", el("span", "label", label), badge,
    typeof detail === "string" ? el("span", "detail", detail) : detail);
}

function reviewCell(pr, conflict) {
  const badges = [];
  const mine = pr.my_review;
  if (mine) {
    badges.push(MY_REVIEW[mine.state]);
  }
  let overall = REVIEW[pr.review] || [pr.review, "quiet"];
  if (isMine(pr) && pr.review === "review_required") {
    overall = pr.requested ? ["他の人のレビュー待ち", "wait"] : ["承認が必要", "wait"];
  }
  // 自分のレビューの状況と重なる全体の状態は、省く
  const same = mine && (pr.review === "none" || (mine.state === "commented" && pr.review === "commented")
    || (mine.state === "requested" && pr.review === "review_required"));
  if (!same) badges.push(overall);
  const notes = mine ? [mine.again ? "再依頼" : "", mine.team ? "チーム宛て" : ""].filter(Boolean) : [];
  return el("div", "cell", el("span", "label", "レビュー"),
    ...badges.map(([text, tone]) => el("span", `status ${tone}`, text)),
    notes.length ? el("span", "detail", notes.join("・")) : null, conflict);
}

function ciDetail(ci) {
  if (ci.failed) return `${ci.total}件中${ci.failed}件が失敗`;
  if (ci.running) return `${ci.total}件中${ci.running}件が実行中`;
  return ci.total ? `${ci.total}件` : null;
}

function sessionButton(session) {
  if (session.archived) {
    const label = el("span", "session archived", el("span", "session-title", session.title),
      el("span", "note", "アーカイブ済み"));
    label.title = `${session.title}(アプリでアーカイブを解除すると開けます)`;
    return label;
  }
  const button = el("button", "session", el("span", "session-title", session.title));
  button.type = "button";
  button.title = `Claudeで開く: ${session.title}`;
  button.addEventListener("click", () => openSession(session.id));
  return button;
}

function row(pr) {
  const link = el("a", "title", pr.title);
  link.dataset.key = pr.url;
  if (pr.url.startsWith("https://github.com/")) link.href = pr.url;
  link.target = "_blank";
  link.rel = "noreferrer";
  const branch = el("span", "branch", pr.branch);
  branch.title = pr.branch;
  const meta = el("p", "meta", pr.draft ? el("span", "status quiet", "下書き") : null,
    el("span", "repo", `${pr.repo}#${pr.number}`),
    el("span", "time", `${ago(Date.parse(pr.updated_at))}に更新`.replace("今に", "今")), branch);
  const main = el("div", "pr", link, meta);
  main.append(el("p", "relations", ...pr.relations.map((r) => el("span", `relation ${r}`, RELATIONS[r])),
    isMine(pr) ? null : el("span", "by", `作成者: ${pr.author}${pr.bot ? "(bot)" : ""}`)));
  const conflict = pr.conflict ? el("span", "status bad", "コンフリクト") : null;
  const unresolved = pr.unresolved
    ? `未解決 ${pr.unresolved}${pr.unresolved_more ? "以上" : ""}` : "";
  const comments = el("div", "cell", el("span", "label", "コメント"),
    el("span", pr.comments ? "count" : "count zero", String(pr.comments)),
    unresolved ? el("span", "detail strong", unresolved) : null);
  const sessions = el("div", "cell sessions");
  if (pr.sessions.length) {
    sessions.append(el("span", "label", "セッション"), ...pr.sessions.map((s) => {
      const button = sessionButton(s);
      button.dataset.key = `${pr.url} ${s.id}`;
      return button;
    }));
  }
  return el("li", `row ${pr.lane}`, main, reviewCell(pr, conflict),
    status("CI", CI[pr.ci.state], ciDetail(pr.ci)), comments, sessions);
}

function renderFilterRow(id, filters, current, prs, choose) {
  if (!$(id).children.length) {   // 作り直すと、押している途中のクリックが消える
    for (const [key, label] of filters) {
      const button = el("button", "", label, el("span", "n"));
      button.type = "button";
      button.addEventListener("click", () => { choose(key); render(); });
      $(id).append(button);
    }
  }
  filters.forEach(([key, , match], i) => {
    const button = $(id).children[i];
    button.setAttribute("aria-pressed", String(current === key));
    button.querySelector(".n").textContent =
      `${prs.filter(match).length}${data && data.problems.length ? "+" : ""}`;   // 欠けがあれば「以上」
  });
}

function renderFilters(prs) {
  renderFilterRow("relations", RELATION_FILTERS, relation, prs, (key) => { relation = key; });
  const related = prs.filter(RELATION_FILTERS.find((f) => f[0] === relation)[2]);
  renderFilterRow("filters", FILTERS, filter, related, (key) => { filter = key; });
}

function rows(key, items, showAll) {
  const open = showAll || expanded.has(key) || items.length <= LANE_LIMIT;
  const list = el("ul", "rows", ...(open ? items : items.slice(0, LANE_LIMIT)).map(row));
  if (showAll || items.length <= LANE_LIMIT) return [list];
  const more = el("button", "more", open ? "折りたたむ" : `ほか${items.length - LANE_LIMIT}件を表示`);
  more.type = "button";
  more.dataset.key = `more ${key}`;
  more.setAttribute("aria-expanded", String(open));
  more.addEventListener("click", () => {
    if (!expanded.delete(key)) expanded.add(key);
    render();
  });
  return [list, more];
}

function message(title, text, isError) {
  return el("div", isError ? "empty error" : "empty", el("h2", "", title), text ? el("p", "", text) : null);
}

function boardContent(prs) {
  if (!prs) {
    if (data && data.error) return [message("PRを取得できませんでした",
      `${data.error.message}解決したら「再取得」を押してください。`, true)];
    if (connectionLost) return [message("ダッシュボードに接続できません", "", true)];
    return [message("PRを読み込んでいます", "")];
  }
  if (!prs.length && data.problems.length) {
    return [message("PRの一覧が不完全です", "取得できた範囲には、オープン中のPRはありません。", true)];
  }
  if (!prs.length) {
    return [message("オープン中のPRはありません", "自分が作成したPRや、レビュー担当・アサインになったPRが、ここに並びます。")];
  }
  const match = FILTERS.find((f) => f[0] === filter)[2];
  const related = RELATION_FILTERS.find((f) => f[0] === relation)[2];
  const words = $("search").value.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = prs.filter((p) => {
    const text = `${p.title} ${p.repo}#${p.number} ${p.branch} ${p.author}`.toLowerCase();
    return match(p) && related(p) && words.every((w) => text.includes(w));
  });
  if (!shown.length) return [message("条件に合うPRはありません", "絞り込みを変えてください。")];
  const lanes = LANES.map(([key, label, hint]) => {
    const items = shown.filter((p) => p.lane === key);
    if (!items.length) return null;
    return el("section", `lane ${key}`,
      el("h2", "", label, el("span", "n", String(items.length)),
        hint ? el("span", "hint", hint) : null),
      el("div", "columns", ...["PR", "レビュー", "CI", "コメント", "Claudeセッション"]
        .map((t) => el("span", "", t))),
      ...rows(key, items, words.length > 0));
  }).filter(Boolean);
  if (filter === "all" && relation === "all" && !words.length && !data.problems.length
      && !prs.some((p) => ["fix", "review"].includes(p.lane) || (p.lane === "draft" && awaitsMe(p)))) {
    const old = prs.filter((p) => p.lane === "stale"
      && (awaitsMe(p) || (isMine(p) && p.problem))).length;
    lanes.unshift(el("p", "clear", "対応が必要なPRはありません。",
      old ? `「しばらく更新なし」には、対応やレビューを待っているPRが${old}件あります。` : ""));
  }
  return lanes;
}

function render() {
  const prs = data && data.prs;
  renderFilters(prs || []);
  $("relations").hidden = $("filters").hidden = $("search").hidden = !(prs && prs.length);

  const notices = [];
  if (connectionLost) notices.push("ダッシュボードのサーバーが止まっています。新しいClaudeセッションを開くと起動します。");
  if (actionError) notices.push(actionError);
  if (data && data.error && prs) notices.push(`${data.error.message} 前回取得した内容を表示しています。`);
  if (data) {
    for (const p of data.problems) {
      if (p.kind === "partial") {
        notices.push(`「${p.label}」の一部を取得できませんでした。組織のSSO認可などを確認してください。`);
      } else {
        notices.push(`「${p.label}」を取得できませんでした。${p.previous ? `前回の内容${p.partial ? "(一部が欠けています)" : ""}を表示しています。` : "一覧には含まれていません。"}${p.message}`);
      }
    }
  }
  $("notice").hidden = !notices.length;
  const noticeText = notices.join("\n");
  if ($("notice").textContent !== noticeText) $("notice").textContent = noticeText;

  $("refresh").disabled = Boolean(data && data.refreshing);
  $("freshness").textContent = data && data.refreshing ? "更新中"
    : data && data.fetched_at ? `${ago(data.fetched_at * 1000)}に取得`.replace("今に", "今") : "";
  const fixes = (prs || []).filter((p) => ["fix", "review"].includes(p.lane)).length;
  document.title = fixes ? `(${fixes}) PR ダッシュボード` : "PR ダッシュボード";

  // 内容が同じなら描き直さない(操作中のフォーカスや選択を失わないため)
  const key = JSON.stringify([prs, data && data.error, data && data.problems, connectionLost, relation, filter,
    [...expanded],
    $("search").value, Math.floor(Date.now() / 60000)]);
  if (key === lastBoard) return;
  lastBoard = key;
  const active = document.activeElement;
  const back = active && active.closest("#board") ? active.dataset.key : null;
  $("board").replaceChildren(...boardContent(prs));
  if (back) {
    const target = [...$("board").querySelectorAll("a,button")].find((n) => n.dataset.key === back);
    if (target) target.focus({ preventScroll: true });
  }
}

async function load(force) {
  try {
    const res = await fetch(force ? "/api/prs?force=1" : "/api/prs");
    if (!res.ok) throw new Error(String(res.status));
    const next = await res.json();
    if (data && data.version !== next.version) return location.reload();   // 新しい版に替わった
    data = next;
    connectionLost = false;
  } catch {
    connectionLost = true;
  }
  render();
}

let timer = 0;
async function poll(force) {
  clearTimeout(timer);
  await load(force);
  clearTimeout(timer);
  const wait = data && data.refreshing && !connectionLost ? 1000 : POLL_MS;
  timer = setTimeout(() => poll(false), wait);
}

async function openSession(id) {
  try {
    const res = await fetch(`/api/sessions/${id}/open`,
      { method: "POST", headers: { "X-PR-Dashboard": "1" } });
    actionError = res.ok ? "" : "セッションを開けませんでした。Claudeデスクトップアプリを確認してください。";
  } catch {
    actionError = "セッションを開けませんでした。";
  }
  render();
}

$("refresh").addEventListener("click", () => poll(true));
$("search").addEventListener("input", render);
document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(false); });
poll(false);
