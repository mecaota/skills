import { useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import { Banner, BaseStyles, Button, Checkbox, CounterLabel, Heading, SegmentedControl, Select, Spinner, Text, TextInput } from "@primer/react";
import { BellIcon, BellSlashIcon, SearchIcon, SyncIcon } from "@primer/octicons-react";
import { Board } from "./board.jsx";
import { FILTER_GROUPS, RELATION_FILTERS, ago, clock } from "./model.js";
import {
  clearFilter, isBusy, notifying, permission, refresh, setHideDependencies, setOwner, setRelation, setSearch, start, toggleFilter, toggleNotify,
  useDashboard,
} from "./store.js";
import { filterMatch, notifyProblem, ownerChoices, splitScope } from "./view.js";
import "@primer/primitives/dist/css/primitives.css";
import "@primer/primitives/dist/css/functional/themes/dark.css";
import "./style.css";

function noticesFor({ data, connectionLost, actionError, notifyTried }) {
  const notices = [];
  if (connectionLost) notices.push("ダッシュボードのサーバーが止まっています。新しいClaudeセッションを開くと起動します。");
  if (actionError) notices.push(actionError);
  const blocked = notifyTried ? notifyProblem(permission(), location.origin) : "";
  if (blocked) notices.push(blocked);
  if (!data) return notices;
  if (data.error && data.prs) notices.push(`${data.error.message} 前回取得した内容を表示しています。解決したら「更新」を押してください。`);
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
  return notices;
}

function freshnessOf(state) {
  const { data, connectionLost } = state;
  if (isBusy(state)) return "更新中";
  if (!data || !data.fetched_at) return "";
  // 警告の帯はスクロールすると隠れるので、固定部分にも失敗を出す
  const failure = connectionLost || data.error ? "更新できませんでした・"
    : data.notion_problem || data.problems.some((p) => p.kind === "failed") ? "一部を更新できませんでした・" : "";
  return `${failure}最終更新 ${clock(data.fetched_at * 1000)}(${ago(data.fetched_at * 1000)})`;
}

// Primer の ToggleSwitch は、読み上げのための <style> を画面に足し、CSP に触れるので使わない
function NotifyButton({ on }) {
  return (
    <Button role="switch" aria-checked={on} className={`notify ${on ? "selected" : ""}`} leadingVisual={on ? BellIcon : BellSlashIcon} onClick={toggleNotify}>
      通知<span aria-hidden="true"> {on ? "ON" : "OFF"}</span>
    </Button>
  );
}

// disabled にすると、フォーカスが外れる。Button の loading は、ToggleSwitch と同じ理由で使わない
function RefreshButton({ busy }) {
  return (
    <Button aria-disabled={busy} leadingVisual={busy ? <Spinner size="small" srText={null} /> : SyncIcon} onClick={refresh}>更新</Button>
  );
}

function Header({ state, hasPrs, children }) {
  const ref = useRef(null);
  useEffect(() => {   // まとまりの見出しを、上部の固定部分のすぐ下に付けるため
    const observer = new ResizeObserver(() => {
      document.documentElement.style.setProperty("--pinned-height", `${ref.current.getBoundingClientRect().height}px`);
    });
    observer.observe(ref.current, { box: "border-box" });
    return () => observer.disconnect();
  }, []);
  return (
    <div ref={ref} className="pinned">
      <header className="top">
        <Heading as="h1" variant="medium">PR</Heading>
        {hasPrs && <TextInput type="search" className="search" leadingVisual={SearchIcon} placeholder="PRを絞り込む" aria-label="PRを絞り込む"
          autoComplete="off" value={state.search} onChange={(event) => setSearch(event.target.value)} />}
        <Text as="p" size="small" className="freshness">{freshnessOf(state)}</Text>
        <NotifyButton on={notifying(state)} />
        <RefreshButton busy={isBusy(state)} />
      </header>
      {children}
    </div>
  );
}

function Scope({ state, excluded, more }) {
  return (
    <div className="scope" role="group" aria-label="一覧に含めるPR">
      <label className="owner">Organization
        <Select className={state.owner ? "active" : undefined} value={state.owner} onChange={(event) => setOwner(event.target.value)}>
          {ownerChoices(state.data.prs, state.owner, state.hideDependencies).map(([name, count]) => (
            <Select.Option key={name} value={name}>{`${name || "すべて"}(${count}${more}件)`}</Select.Option>
          ))}
        </Select>
      </label>
      <label className="checkbox">
        <Checkbox checked={state.hideDependencies} onChange={(event) => setHideDependencies(event.target.checked)} />
        dependencies を除外
      </label>
      <Text size="small" className="muted">{excluded.length > 0 && `${excluded.length}件を除外中`}</Text>
    </div>
  );
}

function Relations({ state, prs, more }) {
  return (
    <div className="segments">
      <SegmentedControl aria-label="自分との関係で絞り込む" onChange={(index) => setRelation(RELATION_FILTERS[index][0])}>
        {RELATION_FILTERS.map(([key, label, match]) => (
          <SegmentedControl.Button key={key} selected={state.relation === key} count={`${prs.filter(match).length}${more}`}>{label}</SegmentedControl.Button>
        ))}
      </SegmentedControl>
    </div>
  );
}

// 狭い画面では横にスクロールする。一部だけ見えているボタンにキーボードで移っても、ブラウザは全体を見せない。
// マウスで押したときは、押している間にボタンが動かないよう、何もしない。
// 別のウィンドウから戻ったときにも呼ばれるので、読んでいる位置を失わないよう、縦には動かさない(scrollIntoView は縦にも動く)
function showFocused({ target, currentTarget: row }) {
  if (!target.matches(":focus-visible")) return;
  const button = target.getBoundingClientRect();
  const box = row.getBoundingClientRect();
  // 行の余白(フォーカスの輪郭を描く場所)の内側までを、見えている範囲とみなす
  const style = getComputedStyle(row);
  const visible = { left: box.left + parseFloat(style.paddingLeft), right: box.right - parseFloat(style.paddingRight) };
  if (button.left < visible.left) row.scrollLeft -= visible.left - button.left;
  else if (button.right > visible.right) row.scrollLeft += button.right - visible.right;
}

// 選んだかどうかは、塗りと枠と件数の色で示す。アイコンを足すと、ボタンの幅が変わり、ほかのボタンが動く(style.css)
function Choice({ selected, count, onClick, children }) {
  return (
    <Button size="small" aria-pressed={selected} className={selected ? "selected" : undefined} count={count} onClick={onClick}>{children}</Button>
  );
}

// 件数は、自分との関係と、もう一方のグループの選択に合うPRを数える。検索は反映しない
function Filters({ state, prs, more }) {
  const related = prs.filter(RELATION_FILTERS.find((f) => f[0] === state.relation)[2]);
  // マージ済みの取得の失敗は、problems に入らない
  const moreOf = (key) => (key === "merged" ? (state.data.merged_problem ? "+" : "") : more);
  // 件数の欄は、いちばん大きくなりうる件数の幅にそろえる。もう一方の行を選ぶと件数の桁が変わり、ボタンの幅が変わるため
  const width = { "--count-chars": String(prs.length).length + (more || state.data.merged_problem ? 1 : 0) };
  return (
    <div className="filters" style={width}>
      {FILTER_GROUPS.map(([group, label, filters]) => {
        const chosen = state.filters[group];
        const others = related.filter(filterMatch(FILTER_GROUPS, state.filters, group));
        return (
          <div key={group} className="filter-group" role="group" aria-label={`${label}で絞り込む`}>
            {/* 狭い画面では、選んだボタンが横にスクロールした先に隠れるので、選んだ数を見出しに出す(広い画面では出さない) */}
            <Text size="small" className="muted group-label" aria-hidden="true">
              {label}{chosen.length > 0 && <CounterLabel className="chosen">{`${chosen.length}件選択中`}</CounterLabel>}
            </Text>
            <div className="choices" onFocus={showFocused}>
              <Choice selected={!chosen.length} count={`${others.length}${more}`} onClick={() => clearFilter(group)}>{`すべての${label}`}</Choice>
              <span className="divider" aria-hidden="true" />
              {filters.map(([key, name, match]) => (
                <Choice key={key} selected={chosen.includes(key)} count={`${others.filter(match).length}${moreOf(key)}`}
                  onClick={() => toggleFilter(group, key)}>{name}</Choice>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function App() {
  const state = useDashboard();
  const { data } = state;
  const scope = splitScope((data && data.prs) || [], state.owner, state.hideDependencies);
  const prs = scope.shown;   // 件数や一覧には、除外したあとのPRだけを使う
  const hasPrs = Boolean(data && data.prs && data.prs.length);
  const more = data && data.problems.length ? "+" : "";   // 欠けがあれば「以上」
  const notices = noticesFor(state);
  const fixes = prs.filter((p) => p.turn === "me").length;
  useEffect(() => {
    document.title = fixes ? `(${fixes}) PR ダッシュボード` : "PR ダッシュボード";
  }, [fixes]);
  return (
    <BaseStyles>
      <Header state={state} hasPrs={hasPrs}>
        {hasPrs && <Scope state={state} excluded={scope.excluded} more={more} />}
        {hasPrs && <Relations state={state} prs={prs} more={more} />}
      </Header>
      {hasPrs && <Filters state={state} prs={prs} more={more} />}
      <div role="status">
        {notices.length > 0 && (
          <Banner id="notice" variant="warning" title="警告" hideTitle className="banner">
            {notices.map((text, i) => <p key={i}>{text}</p>)}
          </Banner>
        )}
      </div>
      <Board state={state} scope={scope} />
    </BaseStyles>
  );
}

createRoot(document.getElementById("root")).render(<App />);
start();
