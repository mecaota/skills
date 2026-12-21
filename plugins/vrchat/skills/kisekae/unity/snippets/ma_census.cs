// アバターのドメイン知識(ボーン、シェイプキー、素体の部品、既存の服の MA の使い方)を集計する。
// プロジェクトで初めて kisekae を使うときに実行し、結果を <project>/.claude/kisekae/avatar.md に書く。
// uloop execute-dynamic-code --code-file で実行する。読むだけで、シーンは変えない。
//
// 出力:
// 1. シーンのアバター(VRCAvatarDescriptor を持つルート)と元の prefab
// 2. DETAIL_AVATAR の詳細
//    - 直下の子(素体の部品)とオン・オフ、SkinnedMeshRenderer ならシェイプキーの数
//    - アーマチュア: Humanoid の主なボーンの割り当てと、Hips からのパス
//    - Humanoid 以外のボーン(胸、しっぽ、耳、髪、スカートなど)のうち、主なボーンの直下にあるもの
//    - BODY_MESH のシェイプキーの全一覧(区切りの名前ごとにまとめ、0 でない値を付ける)
// 3. 既存の服の Shape Changer / Blendshape Sync の使われ方(回数の多い順)
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Collections.Generic;

// ==== CONFIG ====
string AVATAR_NAME_CONTAINS = "";   // 集計するアバターの名前に含まれる文字列。空ならシーンの全アバター
string DETAIL_AVATAR = "";          // 詳細を出すアバター(素体)。空なら、集計対象のうち名前順で先頭
string BODY_MESH = "";              // シェイプキーの全一覧を出すメッシュ。空なら、直下の SkinnedMeshRenderer でシェイプキーが最も多いもの
// ==== /CONFIG ====

var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
var avatars = scene.GetRootGameObjects()
    .Where(g => g.GetComponents<Component>().Any(c => c != null && c.GetType().Name == "VRCAvatarDescriptor"))
    .Where(g => AVATAR_NAME_CONTAINS == "" || g.name.Contains(AVATAR_NAME_CONTAINS)).OrderBy(g => g.name).ToList();
sb.AppendLine("# 1. avatars: " + avatars.Count);
foreach (var g in avatars)
{
    var src = PrefabUtility.GetCorrespondingObjectFromSource(g);
    sb.AppendLine("- " + g.name + (g.activeSelf ? "" : " (off)") + "  prefab=" + (src != null ? AssetDatabase.GetAssetPath(src) : "-"));
}

var detail = DETAIL_AVATAR == "" ? avatars.FirstOrDefault() : avatars.FirstOrDefault(g => g.name == DETAIL_AVATAR);
if (detail == null) { sb.AppendLine("ERROR detail avatar not found: " + DETAIL_AVATAR); return sb.ToString(); }
System.Func<Transform, Transform, string> rel = null;
rel = (root, t) => t == root ? "" : (t.parent == root ? t.name : rel(root, t.parent) + "/" + t.name);

sb.AppendLine("# 2. detail of " + detail.name);
sb.AppendLine("## direct children");
foreach (Transform t in detail.transform)
{
    var smr = t.GetComponent<SkinnedMeshRenderer>();
    var comps = t.GetComponents<Component>().Where(c => c != null && !(c is Transform) && !(c is SkinnedMeshRenderer)).Select(c => c.GetType().Name).Distinct();
    sb.AppendLine("- " + t.name + (t.gameObject.activeSelf ? "" : " (off)")
        + (smr != null && smr.sharedMesh != null ? "  [mesh, " + smr.sharedMesh.blendShapeCount + " shapes]" : "")
        + (comps.Any() ? "  [" + string.Join(",", comps) + "]" : ""));
}

var anim = detail.GetComponent<Animator>();
sb.AppendLine("## armature");
if (anim == null || !anim.isHuman) sb.AppendLine("  (not humanoid)");
else
{
    var hips = anim.GetBoneTransform(HumanBodyBones.Hips);
    sb.AppendLine("  armature root: " + rel(detail.transform, hips.parent) + ", hips: " + hips.name);
    var major = new[] { HumanBodyBones.Hips, HumanBodyBones.Spine, HumanBodyBones.Chest, HumanBodyBones.UpperChest, HumanBodyBones.Neck, HumanBodyBones.Head,
        HumanBodyBones.LeftShoulder, HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand,
        HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot, HumanBodyBones.LeftToes };
    var humanSet = new HashSet<Transform>();
    foreach (HumanBodyBones b in System.Enum.GetValues(typeof(HumanBodyBones)))
    {
        if (b == HumanBodyBones.LastBone) continue;
        var t = anim.GetBoneTransform(b); if (t != null) humanSet.Add(t);
    }
    foreach (var b in major)
    {
        var t = anim.GetBoneTransform(b);
        sb.AppendLine("  " + b + ": " + (t == null ? "(none)" : rel(hips.parent, t)));
    }
    sb.AppendLine("## non-humanoid bones under major bones");
    foreach (var b in new[] { HumanBodyBones.Hips, HumanBodyBones.Spine, HumanBodyBones.Chest, HumanBodyBones.UpperChest, HumanBodyBones.Neck, HumanBodyBones.Head, HumanBodyBones.LeftUpperLeg, HumanBodyBones.RightUpperLeg })
    {
        var t = anim.GetBoneTransform(b); if (t == null) continue;
        var extra = t.Cast<Transform>().Where(c => !humanSet.Contains(c) && c.GetComponent<SkinnedMeshRenderer>() == null).Select(c => c.name + (c.childCount > 0 ? "(+" + c.GetComponentsInChildren<Transform>(true).Length + ")" : "")).ToList();
        if (extra.Count > 0) sb.AppendLine("  " + b + " (" + t.name + "): " + string.Join(", ", extra));
    }
}

var meshes = detail.transform.Cast<Transform>().Select(t => t.GetComponent<SkinnedMeshRenderer>()).Where(s => s != null && s.sharedMesh != null).ToList();
var body = BODY_MESH == "" ? meshes.OrderByDescending(s => s.sharedMesh.blendShapeCount).FirstOrDefault() : meshes.FirstOrDefault(s => s.name == BODY_MESH);
if (body != null)
{
    sb.AppendLine("## shapekeys of " + body.name + " (" + body.sharedMesh.blendShapeCount + ")");
    string group = "(top)"; var items = new List<string>();
    System.Action flush = () => { if (items.Count > 0) sb.AppendLine("  [" + group + "] " + string.Join(", ", items)); items.Clear(); };
    for (int i = 0; i < body.sharedMesh.blendShapeCount; i++)
    {
        var n = body.sharedMesh.GetBlendShapeName(i);
        var w = body.GetBlendShapeWeight(i);
        if (n.StartsWith("-") || n.StartsWith("=") || n.StartsWith("#")) { flush(); group = n.Trim('-', '=', '#', ' '); continue; }
        items.Add(n + (w != 0 ? "=" + w : ""));
    }
    flush();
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
sb.AppendLine("# 3. existing outfits");
sb.AppendLine("## Shape Changer (target : shape (type value) x count)");
foreach (var kv in changer.OrderByDescending(k => k.Value).Take(40)) sb.AppendLine("  " + kv.Key + " x" + kv.Value);
sb.AppendLine("## Blendshape Sync (reference : shape x count)");
foreach (var kv in syncs.OrderByDescending(k => k.Value).Take(30)) sb.AppendLine("  " + kv.Key + " x" + kv.Value);
return sb.ToString();
