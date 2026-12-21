// 服を色違いごとにアバターへ置いて着せる。uloop execute-dynamic-code --code-file で実行する。
// スクラッチパッドにコピーし、CONFIG だけを書き換えて使う。まず DRY_RUN = true で、パスの間違いが無いか確かめる。
//
// - BASE_PREFAB が空でなければ、服ごとにその prefab をシーンのルートに複製し、OUTFITS[].avatar の名前を付ける
//   (既にあればそれを使う)。空なら、OUTFITS[].avatar という名前の既存のアバターに直接置く。
// - 服のルートに ModularAvatarMergeArmature があれば Setup Outfit をしない。無ければ、服のルートの
//   VRCAvatarDescriptor / PipelineManager を外してから Setup Outfit を実行する。
// - scale は他の素体用の服を流用するときの倍率(scale-tables.md)。1 ならルートの倍率を変えない。
// - swaps は "置換元のマテリアル名=>置換先のマテリアルのパス" を ; で区切る。マテリアルだけの色違いに使う。
// - 最初の色だけオンにし、他の色はオフにする。アバター自体はオフにして終わる。
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Collections.Generic;

// ==== CONFIG ====
bool DRY_RUN = true;
string BASE_PREFAB = "Assets/Avatars/MyAvatar.prefab";   // avatar.md の「素体の prefab」
string[] TURN_OFF_ON_COPY = { };   // avatar.md の「複製時にオフにするもの」
var OUTFITS = new (string avatar, float scale, (string name, string prefab, string swaps)[] variants)[] {
    ("MyAvatar_ExampleOutfit", 1f, new[] {
        ("Example_Black", "Assets/ExampleShop/ExampleOutfit/Prefab/MyAvatar/Black.prefab", ""),
        ("Example_Pink",  "Assets/ExampleShop/ExampleOutfit/Prefab/MyAvatar/Black.prefab", "Example_Black=>Assets/ExampleShop/ExampleOutfit/Material/Pink.mat"),
    }),
};
// ==== /CONFIG ====

var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
System.Func<GameObject, bool> hasMA = g => g.GetComponent<nadena.dev.modular_avatar.core.ModularAvatarMergeArmature>() != null
    || g.GetComponentsInChildren<nadena.dev.modular_avatar.core.ModularAvatarMergeArmature>(true).Length > 0;
GameObject basePrefab = string.IsNullOrEmpty(BASE_PREFAB) ? null : AssetDatabase.LoadAssetAtPath<GameObject>(BASE_PREFAB);
if (!string.IsNullOrEmpty(BASE_PREFAB) && basePrefab == null) return "BASE_PREFAB not found: " + BASE_PREFAB;

// validate first
int errors = 0;
foreach (var o in OUTFITS)
    foreach (var v in o.variants)
    {
        if (AssetDatabase.LoadAssetAtPath<GameObject>(v.prefab) == null) { sb.AppendLine("ERROR prefab not found: " + v.prefab); errors++; }
        foreach (var pair in (v.swaps ?? "").Split(';').Where(s => s.Contains("=>")))
        {
            var to = pair.Split(new[] { "=>" }, System.StringSplitOptions.None)[1].Trim();
            if (AssetDatabase.LoadAssetAtPath<Material>(to) == null) { sb.AppendLine("ERROR material not found: " + to); errors++; }
        }
    }
if (DRY_RUN || errors > 0) { sb.AppendLine((DRY_RUN ? "DRY_RUN" : "ABORT") + ": " + errors + " error(s), " + OUTFITS.Sum(o => o.variants.Length) + " variant(s)"); return sb.ToString(); }

foreach (var o in OUTFITS)
{
    var av = scene.GetRootGameObjects().FirstOrDefault(g => g.name == o.avatar);
    if (av == null)
    {
        if (basePrefab == null) { sb.AppendLine("ERROR avatar not found and no BASE_PREFAB: " + o.avatar); continue; }
        av = (GameObject)PrefabUtility.InstantiatePrefab(basePrefab, scene);
        Undo.RegisterCreatedObjectUndo(av, "kisekae");
        av.name = o.avatar;
        foreach (var n in TURN_OFF_ON_COPY) { var t = av.transform.Find(n); if (t != null) t.gameObject.SetActive(false); }
    }
    av.SetActive(true);
    bool first = true;
    foreach (var v in o.variants)
    {
        var go = av.transform.Find(v.name)?.gameObject;
        if (go == null)
        {
            go = (GameObject)PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(v.prefab), av.transform);
            Undo.RegisterCreatedObjectUndo(go, "kisekae");
            go.name = v.name;
            go.transform.localPosition = Vector3.zero;
            go.transform.localRotation = Quaternion.identity;
            if (!Mathf.Approximately(o.scale, 1f)) go.transform.localScale *= o.scale; // prefab のルートの倍率を残す
        }
        go.SetActive(true);
        string st = "already MA";
        if (!hasMA(go))
        {
            foreach (var c in go.GetComponents<Component>().Where(c => c != null && (c.GetType().Name == "VRCAvatarDescriptor" || c.GetType().Name == "PipelineManager")).ToList())
            { Undo.DestroyObjectImmediate(c); sb.AppendLine("  removed " + c.GetType().Name + " from " + go.name); }
            nadena.dev.modular_avatar.core.editor.SetupOutfit.SetupOutfitUI(go);
            st = hasMA(go) ? "setup ok" : "SETUP FAILED (see MA error window)";
        }
        int n = 0;
        var map = (v.swaps ?? "").Split(';').Where(s => s.Contains("=>")).Select(s => s.Split(new[] { "=>" }, System.StringSplitOptions.None))
            .ToDictionary(a => a[0].Trim(), a => AssetDatabase.LoadAssetAtPath<Material>(a[1].Trim()));
        int nulls = 0;
        foreach (var r in go.GetComponentsInChildren<Renderer>(true))
        {
            var mats = r.sharedMaterials; bool ch = false;
            for (int i = 0; i < mats.Length; i++)
            {
                if (mats[i] == null) { nulls++; continue; }
                if (map.TryGetValue(mats[i].name, out var m) && m != null && mats[i] != m) { mats[i] = m; ch = true; n++; }
            }
            if (ch) { Undo.RecordObject(r, "kisekae"); r.sharedMaterials = mats; }
        }
        go.SetActive(first); first = false;
        sb.AppendLine(o.avatar + "/" + v.name + ": " + st + ", scale " + go.transform.localScale.x + ", swapped " + n + (nulls > 0 ? ", NULL MATERIAL SLOTS " + nulls : ""));
    }
    av.SetActive(false);
}
EditorSceneManager.MarkSceneDirty(scene);
return sb.ToString();
