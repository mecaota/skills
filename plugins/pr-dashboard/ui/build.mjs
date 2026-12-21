// ui/src から static/app.js、static/style.css、THIRD_PARTY_NOTICES.md を作る。
//   node build.mjs          作って書き出す
//   node build.mjs --check  作り直した結果が、今のファイルと同じかを確かめる
import { createHash } from "node:crypto";
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import * as esbuild from "esbuild";

const UI = dirname(fileURLToPath(import.meta.url));
const ROOT = join(UI, "..");
const read = (path) => readFileSync(path, "utf8");

const build = (plugins = []) => esbuild.build({
  absWorkingDir: UI,
  entryPoints: ["src/app.jsx"],
  outdir: "out",   // 実際には書き出さない
  bundle: true,
  minify: true,
  write: false,
  metafile: true,
  format: "iife",
  jsx: "automatic",
  target: ["chrome120", "safari17", "firefox121"],
  charset: "utf8",
  legalComments: "none",   // ライセンスは THIRD_PARTY_NOTICES.md にまとめる
  define: { "process.env.NODE_ENV": '"production"' },
  banner: {
    js: "/* ui/src から作ったファイル。直接は編集しない。ライセンスは THIRD_PARTY_NOTICES.md */",
    css: "/* ui/src から作ったファイル。直接は編集しない。ライセンスは THIRD_PARTY_NOTICES.md */",
  },
  plugins,
});

const inputsOf = (result, ext) => Object.entries(
  Object.entries(result.metafile.outputs).find(([path]) => path.endsWith(ext))[1].inputs)
  .filter(([, { bytesInOutput }]) => bytesInOutput > 0).map(([path]) => path);

// esbuild は、使わない部品の JS は除くが、CSS は除かない。1回目の結果に残らなかった部品の CSS を、2回目で空にする。
// Primer の X.module.css.js(クラス名の表)は、同じ部品の CSS を読み込む。表が残っていなければ、その部品は使っていない
function dropUnusedCss(used) {
  return {
    name: "drop-unused-css",
    setup({ onLoad }) {
      onLoad({ filter: /\.module\.css\.js$/ }, ({ path }) => (
        used.has(relative(UI, path)) ? undefined : { contents: "export default {}", loader: "js" }));
    },
  };
}

function notices(result) {
  const paths = [...inputsOf(result, ".js"), ...inputsOf(result, ".css")];
  const names = new Set(paths.map((p) => /^.*node_modules\/((?:@[^/]+\/)?[^/]+)/.exec(p)?.[1]).filter(Boolean));
  const sections = [...names].sort().map((name) => {
    const folder = join(UI, "node_modules", name);
    const { version, license } = JSON.parse(read(join(folder, "package.json")));
    const file = readdirSync(folder).find((f) => /^licen[cs]e/i.test(f));
    // パッケージにライセンスの全文が入っていないものは、licenses/ に置いたものを使う
    const own = join(UI, "licenses", `${name.replace("/", "__")}.txt`);
    const path = file && !existsSync(own) ? join(folder, file) : own;
    if (!existsSync(path)) throw new Error(`${name} のライセンスの全文がない。${relative(UI, path)} に置く`);
    return `## ${name} ${version}(${license})\n\n\`\`\`\n${read(path).replace(/\r\n/g, "\n").trim()}\n\`\`\`\n`;
  });
  return ["# 第三者のソフトウェア\n", "画面(`static/app.js` と `static/style.css`)には、次のソフトウェアを同梱しています。この文書は `ui/build.mjs` が作ります。\n",
    ...sections].join("\n");
}

const first = await build();
const used = new Set(inputsOf(first, ".js"));
const result = await build([dropUnusedCss(used)]);
const output = (ext) => `${result.outputFiles.find((f) => f.path.endsWith(ext)).text.trimEnd()}\n`;
const files = {
  "static/app.js": output(".js"),
  "static/style.css": output(".css"),
  "THIRD_PARTY_NOTICES.md": notices(result),
};

// npm がなくても(tests/test_build.py で)ずれに気づけるように、元のファイルと作ったファイルのハッシュを残す
const sources = ["ui/build.mjs", "ui/package.json", "ui/package-lock.json",
  ...["src", "licenses"].flatMap((d) => readdirSync(join(UI, d)).filter((f) => !f.startsWith(".")).map((f) => `ui/${d}/${f}`))].sort();
const sha256 = (text) => createHash("sha256").update(text).digest("hex");
files["ui/manifest.json"] = `${JSON.stringify({
  sources: Object.fromEntries(sources.map((p) => [p, sha256(readFileSync(join(ROOT, p)))])),
  outputs: Object.fromEntries(Object.entries(files).map(([p, text]) => [p, sha256(text)])),
}, null, 2)}\n`;

if (process.argv.includes("--check")) {
  const stale = Object.keys(files).filter((p) => !existsSync(join(ROOT, p)) || read(join(ROOT, p)) !== files[p]);
  if (stale.length) {
    console.error(`ソースと合っていません: ${stale.join("、")}。npm run build で作り直してください`);
    process.exit(1);
  }
  console.log("ソースと合っています");
} else {
  for (const [path, text] of Object.entries(files)) {
    writeFileSync(join(ROOT, path), text);
    console.log(`${path}\t${Buffer.byteLength(text)}`);
  }
}
