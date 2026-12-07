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

// 一覧に含めるPR(shown)と、dependencies の除外で隠したPR(excluded)に分ける
function splitScope(prs, hideDependencies) {
  const hidden = (p) => hideDependencies && p.dependencies;
  return { shown: prs.filter((p) => !hidden(p)), excluded: prs.filter(hidden) };
}
