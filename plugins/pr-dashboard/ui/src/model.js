// 区分や絞り込みの定義と、表示する文言。DOM に触らない
import {
  AlertIcon, CheckIcon, CircleSlashIcon, CommentIcon, DashIcon, DotFillIcon, EyeIcon, FileDiffIcon, PersonAddIcon,
  QuestionIcon, XIcon,
} from "@primer/octicons-react";
import { badgeFilters, laneFilters } from "./view.js";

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
// 「レビュー」列のバッジのアイコン。キーと文言は REVIEW_BADGES にある
export const REVIEW_ICONS = {
  pending: CommentIcon,
  my_requested: EyeIcon,
  my_approved: CheckIcon,
  my_changes_requested: FileDiffIcon,
  my_commented: CommentIcon,
  my_dismissed: CircleSlashIcon,
  no_reviewer: PersonAddIcon,
  others_review: DotFillIcon,
  approval: DotFillIcon,
  review_required: DotFillIcon,
  changes_requested: FileDiffIcon,
  approved: CheckIcon,
  commented: CommentIcon,
  none: DashIcon,
  conflict: AlertIcon,
};
// 文言とアイコンだけを持つ。色は、サーバーが自分から見て決める(pr.tones)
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
export const awaitsMe = (p) => Boolean(p.my_review && p.my_review.state === "requested");
// 状態は「レビュー」列のバッジ、区分は一覧の小見出しに対応する。
// 同じ名前のボタンが両方にあっても、範囲は違う。状態は、そのバッジが付いたPRをすべて含める。区分は、1つのPRを1か所にだけ入れる
// (サーバーの lane() が決める)ので、バッジが付いていても、下書きや30日以上更新がないPRなどは、別の区分に入る。
// 「CI失敗」と「未解決の指摘」だけは、ほかの列のバッジに対応する。「すべての状態」のほかは、マージ済みのPRを含めない
const FILTERS = [
  ["all", "すべての状態", () => true],
  ...badgeFilters(),
  ["ci", "CI失敗", (p) => p.ci.state === "failure"],
  ["unresolved", "未解決の指摘", (p) => p.unresolved > 0],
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
