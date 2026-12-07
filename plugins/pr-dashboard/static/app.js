"use strict";
// PRのタイトルなど外部由来の文字列は、必ず textContent で入れる(innerHTML は使わない)

const POLL_MS = 15000;
// 次に動く人ごとのまとまり。区分がどれに入るかは、サーバーが決める(pr.turn)
const TURNS = [
  ["me", "自分の作業", [
    ["pending", "submit待ち", "自分のレビューが、まだ送信されていない(Pending)PR"],
    ["fix", "対応が必要", "自分のPRのうち、変更依頼・CIの失敗・コンフリクト・未解決の指摘があるもの"],
    ["review", "要レビュー", "自分がレビューを依頼されている、他の人のPR"],
    ["assigned", "アサインされたPR", "自分がアサインされている、他の人のPR"],
    ["unassigned", "レビュアー未設定", "自分のPRのうち、レビュアーが決まっていないもの"],
    ["draft", "自分の下書き", ""],
  ]],
  ["done", "マージ待ち", [
    ["approved", "マージできそう", "自分のPRのうち、承認済みで、対応することがないもの"],
    ["reviewed", "自分が承認済み", "自分が承認した、他の人のPR"],
  ]],
  ["others", "他の人の作業待ち", [
    ["waiting", "レビュー・CI待ち", "自分のPRのうち、レビューかCIの結果を待っているもの"],
    ["replied", "作成者の対応待ち", "自分が変更依頼かコメントをした、他の人のPR"],
  ]],
  ["other", "その他", [
    ["misc", "他の人の下書きなど", ""],
    ["stale", "しばらく更新なし", "30日以上更新がないPR"],
  ]],
];
const LANE_LIMIT = 8;   // 1つの区分で、はじめに表示する件数
const RELATIONS = {
  author: "自分が作成",
  reviewer: "レビュー担当",
  assignee: "アサイン",
};
// 文言とアイコンだけを持つ。色は、サーバーが自分から見て決める(pr.tones)
const REVIEW = {
  changes_requested: ["変更依頼あり", "file-diff"],
  approved: ["承認済み", "check"],
  review_required: ["レビュー待ち", "dot-fill"],
  commented: ["コメントのみ", "comment"],
  none: ["レビューなし", "dash"],
};
const MY_REVIEW = {
  requested: ["要レビュー", "eye"],
  approved: ["自分は承認済み", "check"],
  changes_requested: ["自分が変更依頼", "file-diff"],
  commented: ["自分はコメント済み", "comment"],
  dismissed: ["自分のレビューは取消", "circle-slash"],
};
const CI = {
  success: ["成功", "check"],
  failure: ["失敗", "x"],
  running: ["実行中", "dot-fill"],
  none: ["なし", "dash"],
  unknown: ["不明", "question"],
};
const RELATION_FILTERS = [
  ["all", "すべて", () => true],
  ...Object.entries(RELATIONS).map(([key, label]) => [key, label, (p) => p.relations.includes(key)]),
];
const isMine = (p) => p.relations.includes("author");
const awaitsMe = (p) => Boolean(p.my_review && p.my_review.state === "requested");
const FILTERS = [
  ["all", "すべての状態", () => true],
  ["pending", "submit待ち", (p) => p.pending],
  ["mine", "要レビュー", awaitsMe],
  ["theirs", "他の人のレビュー待ち", (p) => isMine(p) && p.requested],
  ["changes", "変更依頼あり", (p) => p.review === "changes_requested"],
  ["approved", "承認済み", (p) => p.review === "approved"],
  ["ci", "CI失敗", (p) => p.ci.state === "failure"],
  ["conflict", "コンフリクト", (p) => p.conflict],
  ["unresolved", "未解決の指摘", (p) => p.unresolved > 0],
  ["session", "セッションあり", (p) => p.sessions.length > 0],
];

// @primer/octicons 19.43.0 の path。ライセンスは THIRD_PARTY_NOTICES.md
const ICONS = {
  "alert": [
    "M6.457 1.047c.659-1.234 2.427-1.234 3.086 0l6.082 11.378A1.75 1.75 0 0 1 14.082 15H1.918a1.75 1.75 0 0 1-1.543-2.575Zm1.763.707a.25.25 0 0 0-.44 0L1.698 13.132a.25.25 0 0 0 .22.368h12.164a.25.25 0 0 0 .22-.368Zm.53 3.996v2.5a.75.75 0 0 1-1.5 0v-2.5a.75.75 0 0 1 1.5 0ZM9 11a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z",
  ],
  "alert-24": [
    "M13 17.5a1 1 0 1 1-2 0 1 1 0 0 1 2 0Zm-.25-8.25a.75.75 0 0 0-1.5 0v4.5a.75.75 0 0 0 1.5 0v-4.5Z",
    "M9.836 3.244c.963-1.665 3.365-1.665 4.328 0l8.967 15.504c.963 1.667-.24 3.752-2.165 3.752H3.034c-1.926 0-3.128-2.085-2.165-3.752Zm3.03.751a1.002 1.002 0 0 0-1.732 0L2.168 19.499A1.002 1.002 0 0 0 3.034 21h17.932a1.002 1.002 0 0 0 .866-1.5L12.866 3.994Z",
  ],
  "archive": [
    "M0 2.75C0 1.784.784 1 1.75 1h12.5c.966 0 1.75.784 1.75 1.75v1.5A1.75 1.75 0 0 1 14.25 6H1.75A1.75 1.75 0 0 1 0 4.25ZM1.75 7a.75.75 0 0 1 .75.75v5.5c0 .138.112.25.25.25h10.5a.25.25 0 0 0 .25-.25v-5.5a.75.75 0 0 1 1.5 0v5.5A1.75 1.75 0 0 1 13.25 15H2.75A1.75 1.75 0 0 1 1 13.25v-5.5A.75.75 0 0 1 1.75 7Zm0-4.5a.25.25 0 0 0-.25.25v1.5c0 .138.112.25.25.25h12.5a.25.25 0 0 0 .25-.25v-1.5a.25.25 0 0 0-.25-.25ZM6.25 8h3.5a.75.75 0 0 1 0 1.5h-3.5a.75.75 0 0 1 0-1.5Z",
  ],
  "check": [
    "M13.78 4.22a.75.75 0 0 1 0 1.06l-7.25 7.25a.75.75 0 0 1-1.06 0L2.22 9.28a.751.751 0 0 1 .018-1.042.751.751 0 0 1 1.042-.018L6 10.94l6.72-6.72a.75.75 0 0 1 1.06 0Z",
  ],
  "check-circle": [
    "M0 8a8 8 0 1 1 16 0A8 8 0 0 1 0 8Zm1.5 0a6.5 6.5 0 1 0 13 0 6.5 6.5 0 0 0-13 0Zm10.28-1.72-4.5 4.5a.75.75 0 0 1-1.06 0l-2-2a.751.751 0 0 1 .018-1.042.751.751 0 0 1 1.042-.018l1.47 1.47 3.97-3.97a.751.751 0 0 1 1.042.018.751.751 0 0 1 .018 1.042Z",
  ],
  "chevron-down": [
    "M12.78 5.22a.749.749 0 0 1 0 1.06l-4.25 4.25a.749.749 0 0 1-1.06 0L3.22 6.28a.749.749 0 1 1 1.06-1.06L8 8.939l3.72-3.719a.749.749 0 0 1 1.06 0Z",
  ],
  "chevron-right": [
    "M6.22 3.22a.75.75 0 0 1 1.06 0l4.25 4.25a.75.75 0 0 1 0 1.06l-4.25 4.25a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042L9.94 8 6.22 4.28a.75.75 0 0 1 0-1.06Z",
  ],
  "circle-slash": [
    "M8 0a8 8 0 1 1 0 16A8 8 0 0 1 8 0ZM3.965 13.096a6.5 6.5 0 0 0 9.131-9.131ZM1.5 8a6.474 6.474 0 0 0 1.404 4.035l9.131-9.131A6.499 6.499 0 0 0 1.5 8Z",
  ],
  "comment": [
    "M1 2.75C1 1.784 1.784 1 2.75 1h10.5c.966 0 1.75.784 1.75 1.75v7.5A1.75 1.75 0 0 1 13.25 12H9.06l-2.573 2.573A1.458 1.458 0 0 1 4 13.543V12H2.75A1.75 1.75 0 0 1 1 10.25Zm1.75-.25a.25.25 0 0 0-.25.25v7.5c0 .138.112.25.25.25h2a.75.75 0 0 1 .75.75v2.19l2.72-2.72a.749.749 0 0 1 .53-.22h4.5a.25.25 0 0 0 .25-.25v-7.5a.25.25 0 0 0-.25-.25Z",
  ],
  "comment-discussion": [
    "M1.75 1h8.5c.966 0 1.75.784 1.75 1.75v5.5A1.75 1.75 0 0 1 10.25 10H7.061l-2.574 2.573A1.458 1.458 0 0 1 2 11.543V10h-.25A1.75 1.75 0 0 1 0 8.25v-5.5C0 1.784.784 1 1.75 1ZM1.5 2.75v5.5c0 .138.112.25.25.25h1a.75.75 0 0 1 .75.75v2.19l2.72-2.72a.749.749 0 0 1 .53-.22h3.5a.25.25 0 0 0 .25-.25v-5.5a.25.25 0 0 0-.25-.25h-8.5a.25.25 0 0 0-.25.25Zm13 2a.25.25 0 0 0-.25-.25h-.5a.75.75 0 0 1 0-1.5h.5c.966 0 1.75.784 1.75 1.75v5.5A1.75 1.75 0 0 1 14.25 12H14v1.543a1.458 1.458 0 0 1-2.487 1.03L9.22 12.28a.749.749 0 0 1 .326-1.275.749.749 0 0 1 .734.215l2.22 2.22v-2.19a.75.75 0 0 1 .75-.75h1a.25.25 0 0 0 .25-.25Z",
  ],
  "dash": [
    "M2 7.75A.75.75 0 0 1 2.75 7h10a.75.75 0 0 1 0 1.5h-10A.75.75 0 0 1 2 7.75Z",
  ],
  "dot-fill": [
    "M8 4a4 4 0 1 1 0 8 4 4 0 0 1 0-8Z",
  ],
  "eye": [
    "M8 2c1.981 0 3.671.992 4.933 2.078 1.27 1.091 2.187 2.345 2.637 3.023a1.62 1.62 0 0 1 0 1.798c-.45.678-1.367 1.932-2.637 3.023C11.67 13.008 9.981 14 8 14c-1.981 0-3.671-.992-4.933-2.078C1.797 10.83.88 9.576.43 8.898a1.62 1.62 0 0 1 0-1.798c.45-.677 1.367-1.931 2.637-3.022C4.33 2.992 6.019 2 8 2ZM1.679 7.932a.12.12 0 0 0 0 .136c.411.622 1.241 1.75 2.366 2.717C5.176 11.758 6.527 12.5 8 12.5c1.473 0 2.825-.742 3.955-1.715 1.124-.967 1.954-2.096 2.366-2.717a.12.12 0 0 0 0-.136c-.412-.621-1.242-1.75-2.366-2.717C10.824 4.242 9.473 3.5 8 3.5c-1.473 0-2.825.742-3.955 1.715-1.124.967-1.954 2.096-2.366 2.717ZM8 10a2 2 0 1 1-.001-3.999A2 2 0 0 1 8 10Z",
  ],
  "file-diff": [
    "M1 1.75C1 .784 1.784 0 2.75 0h7.586c.464 0 .909.184 1.237.513l2.914 2.914c.329.328.513.773.513 1.237v9.586A1.75 1.75 0 0 1 13.25 16H2.75A1.75 1.75 0 0 1 1 14.25Zm1.75-.25a.25.25 0 0 0-.25.25v12.5c0 .138.112.25.25.25h10.5a.25.25 0 0 0 .25-.25V4.664a.25.25 0 0 0-.073-.177l-2.914-2.914a.25.25 0 0 0-.177-.073ZM8 3.25a.75.75 0 0 1 .75.75v1.5h1.5a.75.75 0 0 1 0 1.5h-1.5v1.5a.75.75 0 0 1-1.5 0V7h-1.5a.75.75 0 0 1 0-1.5h1.5V4A.75.75 0 0 1 8 3.25Zm-3 8a.75.75 0 0 1 .75-.75h4.5a.75.75 0 0 1 0 1.5h-4.5a.75.75 0 0 1-.75-.75Z",
  ],
  "fold": [
    "M10.896 2H8.75V.75a.75.75 0 0 0-1.5 0V2H5.104a.25.25 0 0 0-.177.427l2.896 2.896a.25.25 0 0 0 .354 0l2.896-2.896A.25.25 0 0 0 10.896 2ZM8.75 15.25a.75.75 0 0 1-1.5 0V14H5.104a.25.25 0 0 1-.177-.427l2.896-2.896a.25.25 0 0 1 .354 0l2.896 2.896a.25.25 0 0 1-.177.427H8.75v1.25Zm-6.5-6.5a.75.75 0 0 0 0-1.5h-.5a.75.75 0 0 0 0 1.5h.5ZM6 8a.75.75 0 0 1-.75.75h-.5a.75.75 0 0 1 0-1.5h.5A.75.75 0 0 1 6 8Zm2.25.75a.75.75 0 0 0 0-1.5h-.5a.75.75 0 0 0 0 1.5h.5ZM12 8a.75.75 0 0 1-.75.75h-.5a.75.75 0 0 1 0-1.5h.5A.75.75 0 0 1 12 8Zm2.25.75a.75.75 0 0 0 0-1.5h-.5a.75.75 0 0 0 0 1.5h.5Z",
  ],
  "git-pull-request": [
    "M1.5 3.25a2.25 2.25 0 1 1 3 2.122v5.256a2.251 2.251 0 1 1-1.5 0V5.372A2.25 2.25 0 0 1 1.5 3.25Zm5.677-.177L9.573.677A.25.25 0 0 1 10 .854V2.5h1A2.5 2.5 0 0 1 13.5 5v5.628a2.251 2.251 0 1 1-1.5 0V5a1 1 0 0 0-1-1h-1v1.646a.25.25 0 0 1-.427.177L7.177 3.427a.25.25 0 0 1 0-.354ZM3.75 2.5a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm0 9.5a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm8.25.75a.75.75 0 1 0 1.5 0 .75.75 0 0 0-1.5 0Z",
  ],
  "git-pull-request-24": [
    "M16 19.25a3.25 3.25 0 1 1 6.5 0 3.25 3.25 0 0 1-6.5 0Zm-14.5 0a3.25 3.25 0 1 1 6.5 0 3.25 3.25 0 0 1-6.5 0Zm0-14.5a3.25 3.25 0 1 1 6.5 0 3.25 3.25 0 0 1-6.5 0ZM4.75 3a1.75 1.75 0 1 0 .001 3.501A1.75 1.75 0 0 0 4.75 3Zm0 14.5a1.75 1.75 0 1 0 .001 3.501A1.75 1.75 0 0 0 4.75 17.5Zm14.5 0a1.75 1.75 0 1 0 .001 3.501 1.75 1.75 0 0 0-.001-3.501Z",
    "M13.405 1.72a.75.75 0 0 1 0 1.06L12.185 4h4.065A3.75 3.75 0 0 1 20 7.75v8.75a.75.75 0 0 1-1.5 0V7.75a2.25 2.25 0 0 0-2.25-2.25h-4.064l1.22 1.22a.75.75 0 0 1-1.061 1.06l-2.5-2.5a.75.75 0 0 1 0-1.06l2.5-2.5a.75.75 0 0 1 1.06 0ZM4.75 7.25A.75.75 0 0 1 5.5 8v8A.75.75 0 0 1 4 16V8a.75.75 0 0 1 .75-.75Z",
  ],
  "git-pull-request-draft": [
    "M3.25 1A2.25 2.25 0 0 1 4 5.372v5.256a2.251 2.251 0 1 1-1.5 0V5.372A2.251 2.251 0 0 1 3.25 1Zm9.5 14a2.25 2.25 0 1 1 0-4.5 2.25 2.25 0 0 1 0 4.5ZM2.5 3.25a.75.75 0 1 0 1.5 0 .75.75 0 0 0-1.5 0ZM3.25 12a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm9.5 0a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5ZM14 7.5a1.25 1.25 0 1 1-2.5 0 1.25 1.25 0 0 1 2.5 0Zm0-4.25a1.25 1.25 0 1 1-2.5 0 1.25 1.25 0 0 1 2.5 0Z",
  ],
  "link-external": [
    "M3.75 2h3.5a.75.75 0 0 1 0 1.5h-3.5a.25.25 0 0 0-.25.25v8.5c0 .138.112.25.25.25h8.5a.25.25 0 0 0 .25-.25v-3.5a.75.75 0 0 1 1.5 0v3.5A1.75 1.75 0 0 1 12.25 14h-8.5A1.75 1.75 0 0 1 2 12.25v-8.5C2 2.784 2.784 2 3.75 2Zm6.854-1h4.146a.25.25 0 0 1 .25.25v4.146a.25.25 0 0 1-.427.177L13.03 4.03 9.28 7.78a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042l3.75-3.75-1.543-1.543A.25.25 0 0 1 10.604 1Z",
  ],
  "person-add": [
    "M7.9 8.548h-.001a5.528 5.528 0 0 1 3.1 4.659.75.75 0 1 1-1.498.086A4.01 4.01 0 0 0 5.5 9.5a4.01 4.01 0 0 0-4.001 3.793.75.75 0 1 1-1.498-.085 5.527 5.527 0 0 1 3.1-4.66 3.5 3.5 0 1 1 4.799 0ZM13.25 0a.75.75 0 0 1 .75.75V2h1.25a.75.75 0 0 1 0 1.5H14v1.25a.75.75 0 0 1-1.5 0V3.5h-1.25a.75.75 0 0 1 0-1.5h1.25V.75a.75.75 0 0 1 .75-.75ZM5.5 4a2 2 0 1 0-.001 3.999A2 2 0 0 0 5.5 4Z",
  ],
  "question": [
    "M0 8a8 8 0 1 1 16 0A8 8 0 0 1 0 8Zm8-6.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM6.92 6.085h.001a.749.749 0 1 1-1.342-.67c.169-.339.436-.701.849-.977C6.845 4.16 7.369 4 8 4a2.756 2.756 0 0 1 1.637.525c.503.377.863.965.863 1.725 0 .448-.115.83-.329 1.15-.205.307-.47.513-.692.662-.109.072-.22.138-.313.195l-.006.004a6.24 6.24 0 0 0-.26.16.952.952 0 0 0-.276.245.75.75 0 0 1-1.248-.832c.184-.264.42-.489.692-.661.103-.067.207-.132.313-.195l.007-.004c.1-.061.182-.11.258-.161a.969.969 0 0 0 .277-.245C8.96 6.514 9 6.427 9 6.25a.612.612 0 0 0-.262-.525A1.27 1.27 0 0 0 8 5.5c-.369 0-.595.09-.74.187a1.01 1.01 0 0 0-.34.398ZM9 11a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z",
  ],
  "search": [
    "M10.68 11.74a6 6 0 0 1-7.922-8.982 6 6 0 0 1 8.982 7.922l3.04 3.04a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215ZM11.5 7a4.499 4.499 0 1 0-8.997 0A4.499 4.499 0 0 0 11.5 7Z",
  ],
  "search-24": [
    "M10.25 2a8.25 8.25 0 0 1 6.34 13.53l5.69 5.69a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215l-5.69-5.69A8.25 8.25 0 1 1 10.25 2ZM3.5 10.25a6.75 6.75 0 1 0 13.5 0 6.75 6.75 0 0 0-13.5 0Z",
  ],
  "sync": [
    "M1.705 8.005a.75.75 0 0 1 .834.656 5.5 5.5 0 0 0 9.592 2.97l-1.204-1.204a.25.25 0 0 1 .177-.427h3.646a.25.25 0 0 1 .25.25v3.646a.25.25 0 0 1-.427.177l-1.38-1.38A7.002 7.002 0 0 1 1.05 8.84a.75.75 0 0 1 .656-.834ZM8 2.5a5.487 5.487 0 0 0-4.131 1.869l1.204 1.204A.25.25 0 0 1 4.896 6H1.25A.25.25 0 0 1 1 5.75V2.104a.25.25 0 0 1 .427-.177l1.38 1.38A7.002 7.002 0 0 1 14.95 7.16a.75.75 0 0 1-1.49.178A5.5 5.5 0 0 0 8 2.5Z",
  ],
  "unfold": [
    "m8.177.677 2.896 2.896a.25.25 0 0 1-.177.427H8.75v1.25a.75.75 0 0 1-1.5 0V4H5.104a.25.25 0 0 1-.177-.427L7.823.677a.25.25 0 0 1 .354 0ZM7.25 10.75a.75.75 0 0 1 1.5 0V12h2.146a.25.25 0 0 1 .177.427l-2.896 2.896a.25.25 0 0 1-.354 0l-2.896-2.896A.25.25 0 0 1 5.104 12H7.25v-1.25Zm-5-2a.75.75 0 0 0 0-1.5h-.5a.75.75 0 0 0 0 1.5h.5ZM6 8a.75.75 0 0 1-.75.75h-.5a.75.75 0 0 1 0-1.5h.5A.75.75 0 0 1 6 8Zm2.25.75a.75.75 0 0 0 0-1.5h-.5a.75.75 0 0 0 0 1.5h.5ZM12 8a.75.75 0 0 1-.75.75h-.5a.75.75 0 0 1 0-1.5h.5A.75.75 0 0 1 12 8Zm2.25.75a.75.75 0 0 0 0-1.5h-.5a.75.75 0 0 0 0 1.5h.5Z",
  ],
  "x": [
    "M3.72 3.72a.75.75 0 0 1 1.06 0L8 6.94l3.22-3.22a.749.749 0 0 1 1.275.326.749.749 0 0 1-.215.734L9.06 8l3.22 3.22a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215L8 9.06l-3.22 3.22a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042L6.94 8 3.72 4.78a.75.75 0 0 1 0-1.06Z",
  ],
};

let data = null;
let relation = "all";
let filter = "all";
const expanded = new Set();   // 全件を表示している区分
const folded = new Set(loadSetting("folded", Array.isArray, []));   // 畳んでいるまとまり(TURNS のキー)
let owner = loadSetting("owner", (v) => typeof v === "string", "");   // 空なら、すべて
const isBoolean = (v) => typeof v === "boolean";
let hideDependencies = loadSetting("hide-dependencies", isBoolean, true);
let lastBoard = "";
let connectionLost = false;
let actionError = "";
let notify = loadSetting("notify", isBoolean, false);
let notifyTried = false;   // この画面で、通知をオンにしようとしたか
let alertsSeen = 0;        // localStorage が使えないときも、同じ通知を繰り返さないため
const openedAt = Date.now();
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

// 今日なら時刻だけ、ほかの日なら日付も付ける
function clock(ms) {
  const at = new Date(ms);
  const time = at.toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" });
  return at.toDateString() === new Date().toDateString() ? time : `${at.getMonth() + 1}/${at.getDate()} ${time}`;
}

const SVG = "http://www.w3.org/2000/svg";

// 文字を補うだけなので、読み上げの対象にしない
function icon(name, size = 16) {
  const svg = document.createElementNS(SVG, "svg");
  for (const [k, v] of [["width", size], ["height", size], ["viewBox", `0 0 ${size} ${size}`], ["aria-hidden", "true"]]) {
    svg.setAttribute(k, v);
  }
  for (const d of ICONS[size === 24 ? `${name}-24` : name]) {
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

function badge([text, name], tone) {
  return el("span", `label ${tone}`, icon(name), text);
}

function withRole(node, role, attrs = {}) {
  node.setAttribute("role", role);   // display: grid にすると、表としての意味が失われるため
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

function reviewCell(pr) {
  const mine = pr.my_review;
  let overall = REVIEW[pr.review] || [pr.review, "dash"];
  if (isMine(pr) && !["approved", "changes_requested"].includes(pr.review)) {
    if (!pr.has_reviewer) overall = ["レビュアー未設定", "person-add"];
    else if (pr.requested) overall = ["他の人のレビュー待ち", "dot-fill"];
    else if (pr.review === "review_required") overall = ["承認待ち", "dot-fill"];
  }
  // 自分のレビューの状況と重なる全体の状態は、省く
  const same = mine && (pr.review === "none" || (mine.state === "commented" && pr.review === "commented")
    || (mine.state === "requested" && pr.review === "review_required"));
  const notes = [mine && mine.again ? "再依頼" : "", mine && mine.team ? "チーム宛て" : "",
    isMine(pr) && pr.answered ? "再依頼済み" : ""].filter(Boolean);
  return el("div", "cell",
    // 依頼されたレビューが下書きにあれば、次にすることは送信
    pr.pending ? badge(["submit待ち", "comment"], "me") : null,
    mine && !(pr.pending && mine.state === "requested") ? badge(MY_REVIEW[mine.state], pr.tones.my_review) : null,
    same ? null : badge(overall, pr.tones.review),
    notes.length ? el("span", "detail", notes.join("・")) : null,
    pr.conflict ? badge(["コンフリクト", "alert"], pr.tones.conflict) : null);
}

function ciDetail(ci) {
  if (ci.failed) return `${ci.total}件中${ci.failed}件が失敗`;
  if (ci.running) return `${ci.total}件中${ci.running}件が実行中`;
  return ci.total ? `${ci.total}件` : null;
}

function sessionButton(session) {
  if (session.archived) {
    const label = el("span", "session archived", icon("archive"), el("span", "session-title", session.title),
      el("span", "label small other", "アーカイブ済み"));
    label.title = `${session.title}(アプリでアーカイブを解除すると開けます)`;
    return label;
  }
  const button = el("button", "btn small session", icon("link-external"), el("span", "session-title", session.title));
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
  const main = el("div", "pr", icon(pr.draft ? "git-pull-request-draft" : "git-pull-request"), link,
    el("p", "meta", pr.draft ? badge(["下書き", "git-pull-request-draft"], pr.tones.draft) : null,
      el("span", "", `${pr.repo}#${pr.number}`),
      el("span", "", `${ago(Date.parse(pr.updated_at))}に更新`.replace("今に", "今")),
      el("span", "branch", pr.branch)),
    el("p", "relations", ...pr.relations.map((r) => el("span", "label small other", RELATIONS[r])),
      isMine(pr) ? null : el("span", "", `作成者: ${pr.author}${pr.bot ? "(bot)" : ""}`)));
  const unresolved = pr.unresolved
    ? `未解決 ${pr.unresolved}${pr.unresolved_more ? "以上" : ""}` : "";
  const comments = el("div", "cell", el("span", "count", icon("comment"), String(pr.comments)),
    unresolved ? badge([unresolved, "comment-discussion"], pr.tones.unresolved) : null);
  const checks = ciDetail(pr.ci);
  const ci = el("div", "cell", badge(CI[pr.ci.state], pr.tones.ci),
    checks ? el("span", "detail", checks) : null);
  const sessions = el("div", "cell", ...pr.sessions.map((s) => {
    const button = sessionButton(s);
    button.dataset.key = `${pr.url} ${s.id}`;
    return button;
  }));
  return withRole(el("tr", "row", withRole(el("th", "", main), "rowheader", { scope: "row" }),
    ...[reviewCell(pr), ci, comments, sessions].map((c) => withRole(el("td", "", c), "cell"))), "row");
}

function renderFilterRow(id, filters, current, prs, choose) {
  if (!$(id).children.length) {   // 作り直すと、押している途中のクリックが消える
    for (const [key, label] of filters) {
      const text = el("span", "text", label);
      text.dataset.text = label;   // 太字になっても幅を変えないため
      const segmented = id === "relations";
      const button = segmented ? el("button", "", el("span", "content", text, el("span", "counter")))
        : el("button", "btn small", text, el("span", "counter"));
      button.type = "button";
      button.addEventListener("click", () => { choose(key); render(); });
      $(id).append(segmented ? el("li", "", button) : button);
    }
  }
  const buttons = $(id).querySelectorAll("button");
  filters.forEach(([key, , match], i) => {
    buttons[i].setAttribute("aria-pressed", String(current === key));
    buttons[i].querySelector(".counter").textContent =
      `${prs.filter(match).length}${data && data.problems.length ? "+" : ""}`;   // 欠けがあれば「以上」
  });
}

function renderFilters(prs) {
  renderFilterRow("relations", RELATION_FILTERS, relation, prs, (key) => { relation = key; });
  const related = prs.filter(RELATION_FILTERS.find((f) => f[0] === relation)[2]);
  renderFilterRow("filters", FILTERS, filter, related, (key) => { filter = key; });
}

function renderOwners(prs) {
  const more = data && data.problems.length ? "+" : "";
  const choices = ownerChoices(prs, owner, hideDependencies);
  const key = JSON.stringify([choices, more]);
  if ($("owner").dataset.choices !== key) {   // 開いている途中の選択肢を、むやみに作り直さない
    $("owner").dataset.choices = key;
    $("owner").replaceChildren(...choices.map(([name, count]) => {
      const option = el("option", "", `${name || "すべて"}(${count}${more}件)`);
      option.value = name;
      return option;
    }));
  }
  $("owner").value = owner;
  $("owner").classList.toggle("active", owner !== "");
}

function laneRows(key, name, hint, items, showAll) {
  const open = showAll || expanded.has(key) || items.length <= LANE_LIMIT;
  const heading = el("th", "group", el("strong", "", name), el("span", "", `${items.length}件`),
    hint ? el("span", "", hint) : null);
  withRole(heading, "columnheader", { scope: "colgroup", colspan: "5" });
  const bodies = [el("tbody", "", withRole(el("tr", "", heading), "row")),
    el("tbody", "", ...(open ? items : items.slice(0, LANE_LIMIT)).map(row))];
  if (!showAll && items.length > LANE_LIMIT) {
    const more = el("button", "btn small invisible", icon(open ? "fold" : "unfold"),
      open ? `はじめの${LANE_LIMIT}件だけを表示` : `ほか${items.length - LANE_LIMIT}件を表示`);
    more.type = "button";
    more.dataset.key = `more ${key}`;
    more.setAttribute("aria-expanded", String(open));
    more.addEventListener("click", () => {
      if (!expanded.delete(key)) expanded.add(key);
      render();
    });
    const cell = withRole(el("td", "wide", more), "cell", { colspan: "5" });
    bodies[1].append(withRole(el("tr", "", cell), "row"));
  }
  return bodies.map((b) => withRole(b, "rowgroup"));
}

// まとまりの見出し。畳んでいても、条件に合うPRがあることがわかるようにする
function turnHeading(turn, label, total, narrowed) {
  const open = !folded.has(turn);
  const button = el("button", "", icon(open ? "chevron-down" : "chevron-right"), label, el("span", "counter", String(total)));
  button.type = "button";
  button.dataset.key = `turn ${turn}`;
  button.setAttribute("aria-expanded", String(open));
  button.addEventListener("click", () => {
    if (!folded.delete(turn)) folded.add(turn);
    saveSetting("folded", [...folded]);
    const top = button.getBoundingClientRect().top;
    render();
    // 固定中の見出しを畳んでも、その見出しが同じ位置に見えるようにする
    const next = document.querySelector(`#turn-${turn} button`);
    if (next) window.scrollBy({ top: next.getBoundingClientRect().top - top, behavior: "instant" });
  });
  const heading = el("h2", "", button,
    !open && narrowed ? el("span", "detail", `条件に合うPRが${total}件あります`) : null);
  heading.id = `turn-${turn}`;
  return heading;
}

function message(title, text, name = "git-pull-request") {
  return el("div", "blankslate", el("span", "icon", icon(name, 24)), el("h2", "", title), text ? el("p", "", text) : null);
}

// 一覧から外しているPRの説明。0件のときに「PRがない」と誤解されないようにする
function scopeNote({ excluded }) {
  return (owner ? `Organizationを「${owner}」に絞り込んでいます。` : "")
    + (excluded.length ? `dependenciesのPRを${excluded.length}件除外しています。` : "");
}

// all は取得したすべてのPR、scope は一覧に含めるPR(splitScope の結果)
function boardContent(all, scope) {
  const prs = all && scope.shown;
  if (!prs) {
    if (data && data.error) return [message("PRを取得できませんでした",
      `${data.error.message}解決したら「更新」を押してください。`, "alert")];
    if (connectionLost) return [message("ダッシュボードに接続できません", "", "alert")];
    return [message("PRを読み込んでいます", "")];
  }
  if (!all.length && data.problems.length) {
    return [message("PRの一覧が不完全です", "取得できた範囲には、オープン中のPRはありません。", "alert")];
  }
  if (!all.length) {
    return [message("オープン中のPRはありません", "自分が作成したPRや、レビュー担当・アサインになったPRが、ここに並びます。")];
  }
  const note = scopeNote(scope);
  if (!prs.length) return [message("表示するPRはありません", `${note}${owner ? "Organizationを「すべて」にすると、ほかのPRも表示します。" : ""}`, "search")];
  const match = FILTERS.find((f) => f[0] === filter)[2];
  const related = RELATION_FILTERS.find((f) => f[0] === relation)[2];
  const words = $("search").value.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = prs.filter((p) => {
    const text = `${p.title} ${p.repo}#${p.number} ${p.branch} ${p.author}`.toLowerCase();
    return match(p) && related(p) && words.every((w) => text.includes(w));
  });
  if (!shown.length) return [message("条件に合うPRはありません", `絞り込みを変えてください。${note}`, "search")];
  const groups = TURNS.map(([turn, label, lanes]) => {
    const total = shown.filter((p) => p.turn === turn).length;
    if (!total) return null;
    const heading = turnHeading(turn, label, total, filter !== "all" || relation !== "all" || words.length > 0);
    if (folded.has(turn)) return el("section", `turn ${turn}`, heading);
    const columns = ["PR", "レビュー", "CI", "コメント", "Claudeセッション"]
      .map((t) => withRole(el("th", "", t), "columnheader", { scope: "col" }));
    const table = el("table", "table",
      withRole(el("thead", "", withRole(el("tr", "", ...columns), "row")), "rowgroup"),
      ...lanes.flatMap(([key, name, hint]) => {
        const items = shown.filter((p) => p.lane === key);
        return items.length ? laneRows(key, name, hint, items, words.length > 0) : [];
      }));
    withRole(table, "table", { "aria-labelledby": heading.id });
    const scroll = el("div", "scroll", table);
    scroll.dataset.label = heading.id;
    return el("section", `turn ${turn}`, heading, scroll);
  }).filter(Boolean);
  if (filter === "all" && relation === "all" && !owner && !words.length && !data.problems.length && !firstScan()
      && !prs.some((p) => p.turn === "me")) {
    const old = prs.filter((p) => p.lane === "stale"
      && (awaitsMe(p) || (isMine(p) && p.problem))).length;
    const title = el("h2", "sr-only", "お知らせ");
    title.id = "clear-title";
    groups.unshift(withRole(el("section", "banner success", el("div", "icon", icon("check-circle")),
      el("div", "content", title, el("p", "", "自分の作業が必要なPRはありません。",
        old ? `「しばらく更新なし」には、対応やレビューを待っているPRが${old}件あります。` : "", note))),
    "region", { "aria-labelledby": title.id }));
  }
  return groups;
}

// submit待ちを初めて探している途中か。「自分の作業はない」とは、まだ言えない
const firstScan = () => Boolean(data && data.scanning && !data.scanned);

function render() {
  const all = data && data.prs;
  const scope = splitScope(all || [], owner, hideDependencies);
  const prs = all && scope.shown;   // 件数や一覧には、除外したあとのPRだけを使う
  renderFilters(scope.shown);
  renderOwners(all || []);
  for (const id of ["scope", "relations", "filters", "search-box"]) $(id).hidden = !(all && all.length);
  $("hide-dependencies").checked = hideDependencies;
  $("excluded").textContent = scope.excluded.length ? `${scope.excluded.length}件を除外中` : "";

  const notices = [];
  if (connectionLost) notices.push("ダッシュボードのサーバーが止まっています。新しいClaudeセッションを開くと起動します。");
  if (actionError) notices.push(actionError);
  const blocked = notifyTried ? notifyProblem(permission(), location.origin) : "";
  if (blocked) notices.push(blocked);
  $("notify").setAttribute("aria-checked", String(notifying()));
  if (data && data.error && prs) notices.push(`${data.error.message} 前回取得した内容を表示しています。解決したら「更新」を押してください。`);
  if (data) {
    let failed = false;
    for (const p of data.problems) {
      if (p.kind === "partial") {
        notices.push(`「${p.label}」の一部を取得できませんでした。組織のSSO認可などを確認してください。`);
      } else {
        failed = true;
        notices.push(`「${p.label}」を取得できませんでした。${p.previous ? `前回の内容${p.partial ? "(一部が欠けています)" : ""}を表示しています。` : "一覧には含まれていません。"}${p.message}`);
      }
    }
    if (failed && !data.error) notices.push("解決したら「更新」を押してください。");
  }
  $("notice").hidden = !notices.length;
  const noticeText = notices.join("\n");
  if ($("notice").dataset.text !== noticeText) {
    $("notice").dataset.text = noticeText;
    $("notice-text").replaceChildren(...notices.map((t) => el("p", "", t)));
  }

  const busy = Boolean(data && data.refreshing && !connectionLost);
  $("refresh").setAttribute("aria-disabled", String(busy));   // disabled にすると、フォーカスが外れる
  $("refresh").classList.toggle("loading", busy);
  // 警告の帯はスクロールすると隠れるので、固定部分にも失敗を出す
  const failure = connectionLost || (data && data.error) ? "更新できませんでした・"
    : data && data.problems.some((p) => p.kind === "failed") ? "一部を更新できませんでした・" : "";
  $("freshness").textContent = busy ? "更新中"
    : data && data.fetched_at ? `${failure}最終更新 ${clock(data.fetched_at * 1000)}(${ago(data.fetched_at * 1000)})` : "";
  const fixes = (prs || []).filter((p) => p.turn === "me").length;
  document.title = fixes ? `(${fixes}) PR ダッシュボード` : "PR ダッシュボード";

  // 内容が同じなら描き直さない(操作中のフォーカスや選択を失わないため)
  const key = JSON.stringify([all, owner, hideDependencies, data && data.error, data && data.problems, firstScan(), connectionLost, relation, filter,
    [...expanded], [...folded],
    $("search").value, Math.floor(Date.now() / 60000)]);
  if (key === lastBoard) return;
  lastBoard = key;
  const active = document.activeElement;
  const back = active && active.closest("#board") ? active.dataset.key : null;
  $("board").replaceChildren(...boardContent(all, scope));
  markScrollable();
  if (back) {
    const target = [...$("board").querySelectorAll("a,button")].find((n) => n.dataset.key === back);
    if (target) target.focus({ preventScroll: true });
  }
}

// 横にはみ出した表だけ、キーボードでスクロールできるようにする
function markScrollable() {
  for (const box of document.querySelectorAll(".scroll")) {
    if (box.scrollWidth > box.clientWidth) {
      withRole(box, "region", { tabindex: "0", "aria-labelledby": box.dataset.label });
    } else {
      for (const name of ["role", "tabindex", "aria-labelledby"]) box.removeAttribute(name);
    }
  }
}

const permission = () => ("Notification" in window ? Notification.permission : "unsupported");
const notifying = () => notify && permission() === "granted";

async function toggleNotify() {
  const turnOn = !notifying();
  const warned = notifyTried && permission() !== "granted";
  if (turnOn && permission() !== "unsupported") await Notification.requestPermission();
  notify = turnOn && permission() === "granted";
  notifyTried = turnOn && !warned;   // 警告が出ているときに押したら、警告を消す
  saveSetting("notify", notify);
  render();
  // ボタンは固定されているが、理由を出す帯は固定されていない
  if (notifyTried && !notify) $("notice").scrollIntoView({ block: "center" });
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

async function load(query) {
  try {
    const res = await fetch(`/api/prs${query}`,
      { headers: { "X-PR-Dashboard": "1" } });
    if (!res.ok) throw new Error(String(res.status));
    const next = await res.json();
    if (data && data.version !== next.version) return location.reload();   // 新しい版に替わった
    await announce(next.alerts || []).catch(() => {});   // 通知を出せなくても、一覧は動かす
    data = next;
    connectionLost = false;
  } catch {
    connectionLost = true;
  }
  render();
}

let timer = 0;
async function poll(query = "") {
  clearTimeout(timer);
  await load(query);
  clearTimeout(timer);
  const wait = data && (data.refreshing || data.scanning) && !connectionLost ? 1000 : POLL_MS;
  timer = setTimeout(() => poll(), wait);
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

$("refresh").addEventListener("click", () => {
  if ($("refresh").getAttribute("aria-disabled") !== "true") poll("?force=1");
});
$("notify").addEventListener("click", toggleNotify);
window.addEventListener("storage", (event) => {   // 別の画面で切り替えた
  if (event.key !== "pr-dashboard.notify") return;
  notify = loadSetting("notify", isBoolean, false);
  render();
});
$("owner").addEventListener("change", (event) => {
  owner = event.target.value;
  saveSetting("owner", owner);
  render();
});
$("hide-dependencies").addEventListener("change", (event) => {
  hideDependencies = event.target.checked;
  saveSetting("hide-dependencies", hideDependencies);
  render();
});
window.addEventListener("resize", markScrollable);
// まとまりの見出しを、上部の固定部分のすぐ下に付けるため
new ResizeObserver(() => {
  document.documentElement.style.setProperty("--pinned-height", `${$("pinned").getBoundingClientRect().height}px`);
}).observe($("pinned"), { box: "border-box" });
$("search").addEventListener("input", render);
// 画面に戻ってきたら、取得を頼む。ブラウザでの自分の操作は、ほかに知る方法がないため。
// 続けて頼んでも、取得するかどうかは、サーバーが前回の取得からの時間で決める
const comeBack = () => { if (!document.hidden) poll("?back=1"); };
document.addEventListener("visibilitychange", comeBack);
window.addEventListener("focus", comeBack);
poll(document.hidden ? "" : "?back=1");
