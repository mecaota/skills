// PRの一覧。PRのタイトルなど外部由来の文字列は、必ず React の子として渡す(HTML として埋め込まない)
import { Component, createRef, memo } from "react";
import { flushSync } from "react-dom";
import { Banner, BranchName, Button, CounterLabel, Heading, Label, Link, Spinner, Text } from "@primer/react";
import { Blankslate, Table } from "@primer/react/experimental";
import {
  AlertIcon, ArchiveIcon, ChevronDownIcon, ChevronRightIcon, CommentDiscussionIcon, CommentIcon, DashIcon,
  FoldIcon, GitMergeIcon, GitPullRequestDraftIcon, GitPullRequestIcon, LinkExternalIcon, SearchIcon, UnfoldIcon,
} from "@primer/octicons-react";
import { CI, FILTER_GROUPS, LANE_LIMIT, RELATIONS, RELATION_FILTERS, REVIEW_ICONS, TURNS, ago, awaitsMe, ciDetail } from "./model.js";
import { openSession, toggleLane, toggleTurn } from "./store.js";
import { REVIEW_BADGES, filterMatch, isDecided, isMine, notionHref, reviewBadges } from "./view.js";

// ------------------------------------------------------------ バッジ

// 次に動く人(pr.tones)ごとの Label の種類。done は「マージ待ち」のことで、Label の done(紫)ではない。紫は merged(マージ済み)だけに使う。
// 成功や承認済み(done)は、まとまりの黄ではなく、GitHub と同じ緑にする
const TONES = { me: "danger", done: "success", others: "success", other: "secondary", merged: "done" };

function Badge({ text, icon: Icon, tone }) {
  return <Label size="large" variant={TONES[tone]} className={`badge ${tone}`}><Icon />{text}</Label>;
}

const REVIEW_TEXT = Object.fromEntries(REVIEW_BADGES);
const ReviewBadge = ({ name, tone }) => <Badge text={REVIEW_TEXT[name] || name} icon={REVIEW_ICONS[name] || DashIcon} tone={tone} />;

const SmallLabel = ({ children }) => <Label variant="secondary">{children}</Label>;

// ------------------------------------------------------------ PRの行

// 表の列([見出し], 幅)
const COLUMNS = [["PR", "レビュー", "CI", "コメント", "Claudeセッション"], "minmax(280px, 1fr) 184px 136px 124px 248px"];
// Notion のページが1つもなければ、列ごと出さない(Notion を使っていない人の画面を変えないため)
const NOTION_COLUMNS = [[...COLUMNS[0], "Notion"], "minmax(280px, 1fr) 184px 136px 124px 232px 200px"];

function ReviewCell({ pr }) {
  const mine = pr.my_review;
  const badges = reviewBadges(pr).map(([name, tone]) => <ReviewBadge key={name} name={name} tone={tone} />);
  const conflict = pr.conflict && badges.pop();   // コンフリクトは、補足の下に出す
  const notes = [mine && mine.again ? "再依頼" : "", mine && mine.team ? "チーム宛て" : "",
    isMine(pr) && pr.answered ? "再依頼済み" : ""].filter(Boolean);
  return (
    <div className="cell">
      {badges}
      {notes.length > 0 && <Text className="detail">{notes.join("・")}</Text>}
      {conflict}
    </div>
  );
}

// 最後の意見だけを出す。「レビュー待ち」などの、もう待っていないものは出さない
function MergedCell({ pr }) {
  const mine = pr.my_review;
  return (
    <div className="cell">
      <Badge text="マージ済み" icon={GitMergeIcon} tone="merged" />
      {mine && <ReviewBadge name={`my_${mine.state}`} tone={pr.tones.my_review} />}
      {isDecided(pr) && <ReviewBadge name={pr.review} tone={pr.tones.review} />}
    </div>
  );
}

function CiCell({ pr }) {
  const [text, icon] = CI[pr.ci.state];
  const checks = ciDetail(pr.ci);
  return (
    <div className="cell">
      <Badge text={text} icon={icon} tone={pr.tones.ci} />
      {checks && <Text className="detail">{checks}</Text>}
    </div>
  );
}

function CommentCell({ pr }) {
  return (
    <div className="cell">
      <span className="count"><CommentIcon />{pr.comments}</span>
      {pr.unresolved > 0 && <Badge text={`未解決 ${pr.unresolved}${pr.unresolved_more ? "以上" : ""}`}
        icon={CommentDiscussionIcon} tone={pr.tones.unresolved} />}
    </div>
  );
}

function Session({ session, focusKey }) {
  const { archived, id, title } = session;
  return (
    <Button size="small" leadingVisual={archived ? ArchiveIcon : LinkExternalIcon}
      className={archived ? "opener archived" : "opener"} title={`Claudeで開く: ${title}${archived ? "(アーカイブ済み)" : ""}`}
      trailingVisual={archived ? <SmallLabel>アーカイブ済み</SmallLabel> : undefined}
      data-key={focusKey} onClick={() => openSession(id)}>
      {title}
    </Button>
  );
}

function NotionPage({ page, focusKey }) {
  const { title, url } = page;
  return (
    <Button as="a" size="small" leadingVisual={LinkExternalIcon} className="opener" title={`Notionで開く: ${title}`}
      data-key={focusKey} href={notionHref(url)} target="_blank" rel="noreferrer">
      {title}
    </Button>
  );
}

function Pr({ pr }) {
  const Icon = pr.merged_at ? GitMergeIcon : pr.draft ? GitPullRequestDraftIcon : GitPullRequestIcon;
  const when = pr.merged_at ? `${ago(Date.parse(pr.merged_at))}にマージ` : `${ago(Date.parse(pr.updated_at))}に更新`;
  return (
    <div className="pr">
      <Icon />
      <Link className="title" muted={pr.turn === "other"} data-key={pr.url} target="_blank" rel="noreferrer"
        href={pr.url.startsWith("https://github.com/") ? pr.url : undefined}>{pr.title}</Link>
      <p className="meta">
        {pr.draft && <Badge text="下書き" icon={GitPullRequestDraftIcon} tone={pr.tones.draft} />}
        <span>{`${pr.repo}#${pr.number}`}</span>
        <span>{when.replace("今に", "今")}</span>
        <BranchName as="span" className="branch">{pr.branch}</BranchName>
      </p>
      <p className="relations">
        {pr.relations.map((r) => <SmallLabel key={r}>{RELATIONS[r]}</SmallLabel>)}
        {!isMine(pr) && <span>{`作成者: ${pr.author}${pr.bot ? "(bot)" : ""}`}</span>}
      </p>
    </div>
  );
}

// minute は、「n分前」を進めるために受け取る
const Row = memo(function Row({ pr, columns, minute }) {
  return (
    <Table.Row className="row">
      <Table.Cell scope="row" className="main"><Pr pr={pr} /></Table.Cell>
      <Table.Cell>{pr.merged_at ? <MergedCell pr={pr} /> : <ReviewCell pr={pr} />}</Table.Cell>
      <Table.Cell>{!pr.merged_at && <CiCell pr={pr} />}</Table.Cell>
      <Table.Cell><CommentCell pr={pr} /></Table.Cell>
      <Table.Cell>
        <div className="cell">
          {pr.sessions.map((s) => <Session key={s.id} session={s} focusKey={`${pr.url} ${s.id}`} />)}
        </div>
      </Table.Cell>
      {columns === NOTION_COLUMNS && (
        <Table.Cell>
          <div className="cell">
            {pr.notion.map((page) => <NotionPage key={page.id} page={page} focusKey={`${pr.url} ${page.id}`} />)}
          </div>
        </Table.Cell>
      )}
    </Table.Row>
  );
});

// ------------------------------------------------------------ 区分とまとまり

// 区分の見出し。Table.Group は、説明を付けられず、件数を英語で読み上げるので使わない
function Lane({ lane: [key, name, hint], items, columns, showAll, expanded, minute }) {
  const open = showAll || expanded.includes(key) || items.length <= LANE_LIMIT;
  return (
    <>
      <Table.Body>
        <Table.Row>
          <Table.Header className="group" colSpan={columns[0].length}>
            <strong>{name}</strong><span>{items.length}件</span>{hint && <span>{hint}</span>}
          </Table.Header>
        </Table.Row>
      </Table.Body>
      <Table.Body>
        {(open ? items : items.slice(0, LANE_LIMIT)).map((pr) => <Row key={pr.url} pr={pr} columns={columns} minute={minute} />)}
        {!showAll && items.length > LANE_LIMIT && (
          <Table.Row>
            <Table.Cell className="wide" colSpan={columns[0].length}>
              <Button size="small" variant="invisible" leadingVisual={open ? FoldIcon : UnfoldIcon} aria-expanded={open}
                className="toggle" data-key={`more ${key}`} onClick={() => toggleLane(key)}>
                {open ? `はじめの${LANE_LIMIT}件だけを表示` : `ほか${items.length - LANE_LIMIT}件を表示`}
              </Button>
            </Table.Cell>
          </Table.Row>
        )}
      </Table.Body>
    </>
  );
}

// 固定中の見出しを畳んでも、その見出しが同じ位置に見えるようにする
function toggleInPlace(button, turn) {
  const { top } = button.getBoundingClientRect();
  flushSync(() => toggleTurn(turn));
  window.scrollBy({ top: button.getBoundingClientRect().top - top, behavior: "instant" });
}

function Turn({ turn: [turn, label, lanes], prs, columns, state, narrowed, showAll, minute }) {
  const open = !state.folded.includes(turn);
  const id = `turn-${turn}`;
  return (
    <section className={`turn ${turn}`}>
      <Heading as="h2" variant="medium" id={id} className="turn-heading">
        <Button variant="invisible" leadingVisual={open ? ChevronDownIcon : ChevronRightIcon} className="toggle" aria-expanded={open}
          data-key={`turn ${turn}`} onClick={(event) => toggleInPlace(event.currentTarget, turn)}>
          {label}<CounterLabel>{prs.length}</CounterLabel>
        </Button>
        {/* 畳んでいても、条件に合うPRがあることがわかるようにする */}
        {!open && narrowed && <Text className="detail">{`条件に合うPRが${prs.length}件あります`}</Text>}
      </Heading>
      {open && (
        <Table aria-labelledby={id} className="table" gridTemplateColumns={columns[1]}>
          <Table.Head>
            <Table.Row>
              {columns[0].map((t) => <Table.Header key={t}>{t}</Table.Header>)}
            </Table.Row>
          </Table.Head>
          {lanes.map((lane) => {
            const items = prs.filter((p) => p.lane === lane[0]);
            return items.length > 0
              && <Lane key={lane[0]} lane={lane} items={items} columns={columns} showAll={showAll} expanded={state.expanded} minute={minute} />;
          })}
        </Table>
      )}
    </section>
  );
}

// ------------------------------------------------------------ 一覧

function Message({ title, text, icon: Icon = GitPullRequestIcon, loading }) {
  return (
    <Blankslate spacious>
      <Blankslate.Visual>{loading ? <Spinner srText={null} /> : <Icon size={24} />}</Blankslate.Visual>
      <Blankslate.Heading>{title}</Blankslate.Heading>
      {text && <Blankslate.Description>{text}</Blankslate.Description>}
    </Blankslate>
  );
}

// 一覧から外しているPRの説明。0件のときに「PRがない」と誤解されないようにする
function scopeNote(owner, { excluded }) {
  return (owner ? `Organizationを「${owner}」に絞り込んでいます。` : "")
    + (excluded.length ? `dependenciesのPRを${excluded.length}件除外しています。` : "");
}

// submit待ちを初めて探している途中か。「自分の作業はない」とは、まだ言えない
const firstScan = (data) => Boolean(data.scanning && !data.scanned);

// scope は一覧に含めるPR(splitScope の結果)
function Content({ state, scope }) {
  const { data, owner, filters, relation } = state;
  const all = data && data.prs;
  if (!all) {
    if (data && data.error) return <Message title="PRを取得できませんでした" text={`${data.error.message}解決したら「更新」を押してください。`} icon={AlertIcon} />;
    if (state.connectionLost) return <Message title="ダッシュボードに接続できません" icon={AlertIcon} />;
    return <Message title="PRを読み込んでいます" loading />;
  }
  if (!all.length && data.problems.length) {
    return <Message title="PRの一覧が不完全です" text="取得できた範囲には、オープン中のPRはありません。" icon={AlertIcon} />;
  }
  if (!all.length) {
    return <Message title="オープン中のPRはありません" text="自分が作成したPRや、レビュー担当・アサインになったPRが、ここに並びます。" />;
  }
  const prs = scope.shown;
  const note = scopeNote(owner, scope);
  if (!prs.length) return <Message title="表示するPRはありません" text={`${note}${owner ? "Organizationを「すべて」にすると、ほかのPRも表示します。" : ""}`} icon={SearchIcon} />;
  const match = filterMatch(FILTER_GROUPS, filters);
  const related = RELATION_FILTERS.find((f) => f[0] === relation)[2];
  const words = state.search.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = prs.filter((p) => {
    const text = `${p.title} ${p.repo}#${p.number} ${p.branch} ${p.author}`.toLowerCase();
    return match(p) && related(p) && words.every((w) => text.includes(w));
  });
  if (!shown.length) return <Message title="条件に合うPRはありません" text={`絞り込みを変えてください。${note}`} icon={SearchIcon} />;
  const narrowed = Object.values(filters).some((keys) => keys.length > 0) || relation !== "all" || words.length > 0;
  const clear = !narrowed && !owner && !data.problems.length && !firstScan(data) && !prs.some((p) => p.turn === "me");
  const old = clear ? prs.filter((p) => p.lane === "stale" && (awaitsMe(p) || (isMine(p) && p.problem))).length : 0;
  const minute = Math.floor(Date.now() / 60000);
  const columns = all.some((p) => p.notion.length) ? NOTION_COLUMNS : COLUMNS;   // 絞り込んでも、列は変えない
  return (
    <>
      {clear && (
        <Banner variant="success" title="お知らせ" hideTitle className="banner">
          自分の作業が必要なPRはありません。{old > 0 && `「しばらく更新なし」には、対応やレビューを待っているPRが${old}件あります。`}{note}
        </Banner>
      )}
      {TURNS.map((turn) => {
        const items = shown.filter((p) => p.turn === turn[0]);
        return items.length > 0 && <Turn key={turn[0]} turn={turn} prs={items} columns={columns} state={state}
          narrowed={narrowed} showAll={words.length > 0} minute={minute} />;
      })}
    </>
  );
}

// 更新でPRが別の区分に移ると、要素が作り直される。操作中のフォーカスを、同じPRの要素に戻す
export class Board extends Component {
  root = createRef();

  getSnapshotBeforeUpdate() {
    const active = document.activeElement;
    return this.root.current.contains(active) ? active.dataset.key : null;
  }

  componentDidUpdate(_props, _state, key) {
    if (!key || this.root.current.contains(document.activeElement)) return;
    const target = [...this.root.current.querySelectorAll("[data-key]")].find((n) => n.dataset.key === key);
    if (target) target.focus({ preventScroll: true });
  }

  render() {
    const { data } = this.props.state;
    return (
      <main ref={this.root}>
        <Content {...this.props} />
        {data && data.prs && data.merged_problem && <Text as="p" size="small" className="merged-problem muted">マージ済みのPRに、取得できなかったものがあります。</Text>}
        {data && data.prs && data.notion_problem && <Text as="p" size="small" className="merged-problem muted">Notionのリンクに、取得できなかったものがあります。「更新」を押すと、読み直します。</Text>}
      </main>
    );
  }
}
