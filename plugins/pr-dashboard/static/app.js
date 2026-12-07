"use strict";
// PRのタイトルなど外部由来の文字列は、必ず textContent で入れる(innerHTML は使わない)

const POLL_MS = 15000;
const LANES = [
  ["fix", "対応が必要", "変更依頼・CIの失敗・コンフリクトがあるPR"],
  ["approved", "マージできそう", "承認済みで、CIの失敗やコンフリクトがないPR"],
  ["waiting", "レビュー待ち", "レビューを依頼しているPR"],
  ["idle", "レビュー依頼なし", "レビューの依頼が残っていないPR"],
  ["draft", "下書き", ""],
  ["stale", "しばらく更新なし", "30日以上更新がないPR"],
];
const REVIEW = {
  changes_requested: ["変更依頼あり", "bad"],
  approved: ["承認済み", "good"],
  review_required: ["レビュー待ち", "wait"],
  commented: ["コメントのみ", "wait"],
  none: ["レビューなし", "quiet"],
};
const CI = {
  success: ["成功", "good"],
  failure: ["失敗", "bad"],
  running: ["実行中", "wait"],
  none: ["なし", "quiet"],
  unknown: ["不明", "quiet"],
};
const FILTERS = [
  ["all", "すべて", () => true],
  ["changes", "変更依頼あり", (p) => p.review === "changes_requested"],
  ["ci", "CI失敗", (p) => p.ci.state === "failure"],
  ["conflict", "コンフリクト", (p) => p.conflict],
  ["approved", "承認済み", (p) => p.review === "approved"],
  ["unresolved", "未解決の指摘", (p) => p.unresolved > 0],
  ["session", "セッションあり", (p) => p.sessions.length > 0],
];

let data = null;
let filter = "all";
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
  return el("li", `row ${pr.lane}`, main, status("レビュー", REVIEW[pr.review] || [pr.review, "quiet"], conflict),
    status("CI", CI[pr.ci.state], ciDetail(pr.ci)), comments, sessions);
}

function renderFilters(prs) {
  if (!$("filters").children.length) {   // 作り直すと、押している途中のクリックが消える
    for (const [key, label] of FILTERS) {
      const button = el("button", "", label, el("span", "n"));
      button.type = "button";
      button.addEventListener("click", () => { filter = key; render(); });
      $("filters").append(button);
    }
  }
  FILTERS.forEach(([key, , match], i) => {
    const button = $("filters").children[i];
    button.setAttribute("aria-pressed", String(filter === key));
    button.querySelector(".n").textContent = String(prs.filter(match).length);
  });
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
  if (!prs.length) {
    return [message("オープン中のPRはありません", "PRを出すと、ここに並びます。")];
  }
  const match = FILTERS.find((f) => f[0] === filter)[2];
  const words = $("search").value.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = prs.filter((p) => {
    const text = `${p.title} ${p.repo}#${p.number} ${p.branch}`.toLowerCase();
    return match(p) && words.every((w) => text.includes(w));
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
      el("ul", "rows", ...items.map(row)));
  }).filter(Boolean);
  if (filter === "all" && !words.length && !prs.some((p) => p.lane === "fix")) {
    const old = prs.filter((p) => p.lane === "stale" && (p.review === "changes_requested"
      || p.ci.state === "failure" || p.conflict)).length;
    lanes.unshift(el("p", "clear", "対応が必要なPRはありません。",
      old ? `「しばらく更新なし」には、変更依頼・CIの失敗・コンフリクトのあるPRが${old}件あります。` : ""));
  }
  return lanes;
}

function render() {
  const prs = data && data.prs;
  renderFilters(prs || []);
  $("filters").hidden = $("search").hidden = !(prs && prs.length);

  const notices = [];
  if (connectionLost) notices.push("ダッシュボードのサーバーが止まっています。新しいClaudeセッションを開くと起動します。");
  if (actionError) notices.push(actionError);
  if (data && data.error && prs) notices.push(`${data.error.message} 前回取得した内容を表示しています。`);
  if (data && data.partial) notices.push("一部のPRを取得できませんでした。組織のSSO認可などを確認してください。");
  $("notice").hidden = !notices.length;
  const noticeText = notices.join("\n");
  if ($("notice").textContent !== noticeText) $("notice").textContent = noticeText;

  $("refresh").disabled = Boolean(data && data.refreshing);
  $("freshness").textContent = data && data.refreshing ? "更新中"
    : data && data.fetched_at ? `${ago(data.fetched_at * 1000)}に取得`.replace("今に", "今") : "";
  const fixes = (prs || []).filter((p) => p.lane === "fix").length;
  document.title = fixes ? `(${fixes}) PR ダッシュボード` : "PR ダッシュボード";

  // 内容が同じなら描き直さない(操作中のフォーカスや選択を失わないため)
  const key = JSON.stringify([prs, data && data.error, connectionLost, filter,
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
