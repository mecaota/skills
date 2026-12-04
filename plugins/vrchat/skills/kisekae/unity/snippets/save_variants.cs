// 着せ替え後のアバターを Prefab Variant として保存する。uloop execute-dynamic-code --code-file で実行する。
// スクラッチパッドにコピーし、CONFIG だけを書き換えて使う。保存先は毎回ユーザーに聞いてから書く。まず DRY_RUN = true で確かめる。
//
// - AVATARS: 保存するアバター(シーンのルートの名前)。素体の prefab のインスタンスなら、その Variant として保存される。
// - OUT_PATH: 保存先。{scene} はシーン名、{avatar} はアバター名に置き換わる。フォルダーが無ければ作る。
// - OVERWRITE = false なら、同じパスに prefab があるものは飛ばす。
// - CONNECT = true なら、シーンのアバターを、保存した Variant のインスタンスにつなぎ替える(SaveAsPrefabAssetAndConnect)。
// - 保存後、prefab の種類が Variant か、元の prefab が何かを報告する。
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;

// ==== CONFIG ====
bool DRY_RUN = true;
string[] AVATARS = { "MyAvatar_ExampleOutfit" };
string OUT_PATH = "Assets/Avatars/{scene}/{avatar}.prefab";
bool OVERWRITE = false;
bool CONNECT = true;
// ==== /CONFIG ====

var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
System.Action<string> ensureFolder = null;
ensureFolder = folder =>
{
    if (AssetDatabase.IsValidFolder(folder)) return;
    var parent = System.IO.Path.GetDirectoryName(folder).Replace('\\', '/');
    ensureFolder(parent);
    AssetDatabase.CreateFolder(parent, System.IO.Path.GetFileName(folder));
};
int saved = 0;
foreach (var name in AVATARS)
{
    var go = scene.GetRootGameObjects().FirstOrDefault(g => g.name == name);
    if (go == null) { sb.AppendLine("ERROR not found: " + name); continue; }
    var path = OUT_PATH.Replace("{scene}", scene.name).Replace("{avatar}", name);
    var src = PrefabUtility.GetCorrespondingObjectFromSource(go);
    var baseInfo = src != null ? AssetDatabase.GetAssetPath(src) : "(not a prefab instance: saved as a regular prefab)";
    bool exists = AssetDatabase.LoadAssetAtPath<GameObject>(path) != null;
    if (exists && !OVERWRITE) { sb.AppendLine("skip (exists): " + path); continue; }
    if (DRY_RUN) { sb.AppendLine("would save: " + name + " -> " + path + "  base=" + baseInfo + (exists ? "  (overwrite)" : "")); continue; }
    ensureFolder(System.IO.Path.GetDirectoryName(path).Replace('\\', '/'));
    bool ok;
    GameObject asset = CONNECT
        ? PrefabUtility.SaveAsPrefabAssetAndConnect(go, path, InteractionMode.AutomatedAction, out ok)
        : PrefabUtility.SaveAsPrefabAsset(go, path, out ok);
    if (!ok || asset == null) { sb.AppendLine("ERROR save failed: " + path); continue; }
    var type = PrefabUtility.GetPrefabAssetType(asset);
    var parent = PrefabUtility.GetCorrespondingObjectFromSource(asset);
    sb.AppendLine("saved: " + path + "  type=" + type + "  base=" + (parent != null ? AssetDatabase.GetAssetPath(parent) : "-"));
    saved++;
}
if (!DRY_RUN && saved > 0 && CONNECT) EditorSceneManager.MarkSceneDirty(scene);
sb.AppendLine((DRY_RUN ? "DRY_RUN: " : "") + "saved " + saved);
return sb.ToString();
