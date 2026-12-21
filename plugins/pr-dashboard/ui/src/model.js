// 区分や絞り込みの定義と、表示する文言。DOM に触らない
import {
  CheckIcon, CircleSlashIcon, CommentIcon, DashIcon, DotFillIcon, EyeIcon, FileDiffIcon, QuestionIcon, XIcon,
} from "@primer/octicons-react";
import { laneFilters } from "./view.js";

// 次に動く人ごとのまとまり。区分がどれに入るかは、サーバーが決める(pr.turn)
export const TURNS = [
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
  ["merged", "マージ済み", [
    ["merged_author", "自分が作成したPR", "マージから7日以内の、自分のPR"],
    ["merged_reviewer", "自分がレビューしたPR", "マージから7日以内の、自分がレビュー担当だった他の人のPR"],
    ["merged_assignee", "アサインされたPR", "マージから7日以内の、自分がアサインされていた他の人のPR"],
  ]],
];
export const LANE_LIMIT = 8;   // 1つの区分で、はじめに表示する件数
export const RELATIONS = {
  author: "自分が作成",
  reviewer: "レビュー担当",
  assignee: "アサイン",
};
// 文言とアイコンだけを持つ。色は、サーバーが自分から見て決める(pr.tones)
export const REVIEW = {
  changes_requested: ["変更依頼あり", FileDiffIcon],
  approved: ["承認済み", CheckIcon],
  review_required: ["レビュー待ち", DotFillIcon],
  commented: ["コメントのみ", CommentIcon],
  none: ["レビューなし", DashIcon],
};
export const MY_REVIEW = {
  requested: ["要レビュー", EyeIcon],
  approved: ["自分は承認済み", CheckIcon],
  changes_requested: ["自分が変更依頼", FileDiffIcon],
  commented: ["自分はコメント済み", CommentIcon],
  dismissed: ["自分のレビューは取消", CircleSlashIcon],
};
export const CI = {
  success: ["成功", CheckIcon],
  failure: ["失敗", XIcon],
  running: ["実行中", DotFillIcon],
  none: ["なし", DashIcon],
  unknown: ["不明", QuestionIcon],
};
export const RELATION_FILTERS = [
  ["all", "すべて", () => true],
  ...Object.entries(RELATIONS).map(([key, label]) => [key, label, (p) => p.relations.includes(key)]),
];
export const isMine = (p) => p.relations.includes("author");
export const awaitsMe = (p) => Boolean(p.my_review && p.my_review.state === "requested");
// 状態の絞り込みは、これからの作業を探すためのものなので、マージ済みのPRを含めない(「すべての状態」と「セッションあり」を除く)。
// 「submit待ち」と「要レビュー」は区分にあるので、同じ名前のものを状態には置かない。
// 区分の「要レビュー」には、バッジと違い、submit待ち、30日以上更新がないPR、下書きは入らない(サーバーの lane() が先に別の区分に決める)
const FILTERS = [
  ["all", "すべての状態", () => true],
  ["theirs", "他の人のレビュー待ち", (p) => isMine(p) && p.requested],
  ["changes", "変更依頼あり", (p) => !p.merged_at && p.review === "changes_requested"],
  ["approved", "承認済み", (p) => !p.merged_at && p.review === "approved"],
  ["ci", "CI失敗", (p) => p.ci.state === "failure"],
  ["conflict", "コンフリクト", (p) => p.conflict],
  ["unresolved", "未解決の指摘", (p) => p.unresolved > 0],
  ["session", "セッションあり", (p) => p.sessions.length > 0],
];
// マージ済みの区分は自分との関係で分けたものなので、1つにまとめる。関係では RELATION_FILTERS で絞り込める
const LANE_FILTERS = [...laneFilters(TURNS), ["merged", "最近マージされたPR", (p) => Boolean(p.merged_at)]];
// 選べるのは、両方を合わせて1つだけ
export const FILTER_GROUPS = [["状態", FILTERS], ["区分", LANE_FILTERS]];
export const matchOf = (key) => FILTER_GROUPS.flatMap(([, filters]) => filters).find((f) => f[0] === key)[2];

export function ago(ms) {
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
export function clock(ms) {
  const at = new Date(ms);
  const time = at.toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" });
  return at.toDateString() === new Date().toDateString() ? time : `${at.getMonth() + 1}/${at.getDate()} ${time}`;
}

export function ciDetail(ci) {
  if (ci.failed) return `${ci.total}件中${ci.failed}件が失敗`;
  if (ci.running) return `${ci.total}件中${ci.running}件が実行中`;
  return ci.total ? `${ci.total}件` : null;
}
