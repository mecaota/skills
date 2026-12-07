"use strict";
// 画面の設定の保存と、一覧に含めるPRの決定。DOM に触らないので、単体でテストできる

// localStorage が使えない、または中身が壊れているときは、既定値で動かす
function loadSetting(key, valid, fallback) {
  try {
    const value = JSON.parse(localStorage.getItem(`pr-dashboard.${key}`));
    return valid(value) ? value : fallback;
  } catch {
    return fallback;
  }
}

function saveSetting(key, value) {
  try {
    localStorage.setItem(`pr-dashboard.${key}`, JSON.stringify(value));
  } catch {
    // 保存できなくても、画面を開いている間は効く
  }
}

const ownerOf = (pr) => pr.repo.split("/")[0];

// 一覧に含めるPR(shown)と、dependencies の除外で隠したPR(excluded)に分ける。
// owner が空なら、すべてのOrganizationを含める
function splitScope(prs, owner, hideDependencies) {
  const owned = prs.filter((p) => !owner || ownerOf(p) === owner);
  const hidden = (p) => hideDependencies && p.dependencies;
  return { shown: owned.filter((p) => !hidden(p)), excluded: owned.filter(hidden) };
}

// Organizationの選択肢([Organization, 件数])。選択中のOrganizationは、PRがなくなっても残す
function ownerChoices(prs, owner, hideDependencies) {
  const names = new Set(prs.map(ownerOf));
  if (owner) names.add(owner);
  const sorted = [...names].sort((a, b) => a.localeCompare(b, "en", { sensitivity: "base" }));
  return ["", ...sorted].map((name) => [name, splitScope(prs, name, hideDependencies).shown.length]);
}
