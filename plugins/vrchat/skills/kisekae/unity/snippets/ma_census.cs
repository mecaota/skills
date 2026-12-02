// シーン内のアバターと、既存の服の MA の使い方を集計する。新しい素体を references/avatars.md に書くときに使う。
// uloop execute-dynamic-code --code-file で実行する。読むだけで、シーンは変えない。
//
// 出力:
// - アバター(VRCAvatarDescriptor を持つルート)ごとの、元の prefab、直下の SkinnedMeshRenderer(体のメッシュの候補)と
//   シェイプキーの数、_OFF / Breast / Chest / Nipple / Waist / Foot を含むシェイプキーと現在値
// - Shape Changer で使われている (対象メッシュ, シェイプキー, 種類, 値) の回数
// - Blendshape Sync で同期されているシェイプキーの回数
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Collections.Generic;

// ==== CONFIG ====
string AVATAR_NAME_CONTAINS = "";   // 空ならシーンの全アバター。例: "MyAvatar"
int DETAIL_AVATARS = 1;              // シェイプキーの詳細を出すアバターの数(名前順で先頭から)
// ==== /CONFIG ====

var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
var avatars = scene.GetRootGameObjects()
    .Where(g => g.GetComponents<Component>().Any(c => c != null && c.GetType().Name == "VRCAvatarDescriptor"))
    .Where(g => AVATAR_NAME_CONTAINS == "" || g.name.Contains(AVATAR_NAME_CONTAINS)).OrderBy(g => g.name).ToList();
sb.AppendLine("avatars: " + avatars.Count);
foreach (var g in avatars)
{
    var src = PrefabUtility.GetCorrespondingObjectFromSource(g);
    sb.AppendLine("- " + g.name + (g.activeSelf ? "" : " (off)") + "  prefab=" + (src != null ? AssetDatabase.GetAssetPath(src) : "-"));
}
System.Func<string, bool> interesting = n => n.Contains("_OFF") || n.Contains("Breast") || n.Contains("Chest") || n.Contains("Nipple") || n.Contains("Waist") || n.Contains("Foot");
foreach (var g in avatars.Take(DETAIL_AVATARS))
{
    sb.AppendLine("## direct meshes of " + g.name);
    foreach (Transform t in g.transform)
    {
        var smr = t.GetComponent<SkinnedMeshRenderer>();
        if (smr == null || smr.sharedMesh == null) continue;
        var keys = Enumerable.Range(0, smr.sharedMesh.blendShapeCount).Select(i => (n: smr.sharedMesh.GetBlendShapeName(i), w: smr.GetBlendShapeWeight(i))).ToList();
        sb.AppendLine("  " + t.name + (t.gameObject.activeSelf ? "" : " (off)") + ": " + keys.Count + " shapes");
        var hit = keys.Where(k => interesting(k.n)).ToList();
        if (hit.Count > 0) sb.AppendLine("    " + string.Join(", ", hit.Select(k => k.n + (k.w != 0 ? "=" + k.w : ""))));
    }
}
var changer = new Dictionary<string, int>();
var syncs = new Dictionary<string, int>();
foreach (var g in avatars)
{
    foreach (var sc in g.GetComponentsInChildren<nadena.dev.modular_avatar.core.ModularAvatarShapeChanger>(true))
    {
        var arr = new SerializedObject(sc).FindProperty("m_shapes");
        for (int i = 0; i < arr.arraySize; i++)
        {
            var e = arr.GetArrayElementAtIndex(i);
            // 変数名 ct は uloop の CancellationToken と衝突するので使わない
            var changeType = e.FindPropertyRelative("ChangeType");
            var key = e.FindPropertyRelative("Object").FindPropertyRelative("referencePath").stringValue + " : " + e.FindPropertyRelative("ShapeName").stringValue
                + " (" + changeType.enumNames[changeType.enumValueIndex] + " " + e.FindPropertyRelative("Value").floatValue + ")";
            changer[key] = changer.TryGetValue(key, out var c) ? c + 1 : 1;
        }
    }
    foreach (var bs in g.GetComponentsInChildren<nadena.dev.modular_avatar.core.ModularAvatarBlendshapeSync>(true))
    {
        var arr = new SerializedObject(bs).FindProperty("Bindings");
        for (int i = 0; i < arr.arraySize; i++)
        {
            var e = arr.GetArrayElementAtIndex(i);
            var key = e.FindPropertyRelative("ReferenceMesh").FindPropertyRelative("referencePath").stringValue + " : " + e.FindPropertyRelative("Blendshape").stringValue;
            syncs[key] = syncs.TryGetValue(key, out var c) ? c + 1 : 1;
        }
    }
}
sb.AppendLine("## Shape Changer (target : shape (type value) x count)");
foreach (var kv in changer.OrderByDescending(k => k.Value).Take(40)) sb.AppendLine("  " + kv.Key + " x" + kv.Value);
sb.AppendLine("## Blendshape Sync (reference : shape x count)");
foreach (var kv in syncs.OrderByDescending(k => k.Value).Take(30)) sb.AppendLine("  " + kv.Key + " x" + kv.Value);
return sb.ToString();
