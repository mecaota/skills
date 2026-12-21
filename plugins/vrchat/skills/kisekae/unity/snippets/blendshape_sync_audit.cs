// 服の MA の参照と、シェイプキーの同期漏れを調べる。uloop execute-dynamic-code --code-file で実行する。
// スクラッチパッドにコピーし、CONFIG だけを書き換えて使う。まず APPLY = false で報告を見てから、true で実行する。
//
// 1. 参照の確認: 服の Shape Changer(Object)と Blendshape Sync(ReferenceMesh)の referencePath が、アバターの中に実在するか。
//    他の素体用の服では、素体のメッシュ名の大文字・小文字が違う(例: Body_Base と Body_base)ことがあり、MA は見つけられない。
//    大文字・小文字だけ違うものが見つかれば fixable、無ければ broken と報告する。APPLY = true なら fixable を正しいパスに直す。
// 2. 同期漏れの確認: 服のメッシュのシェイプキーのうち、素体のメッシュと同名のものが、参照の正しい Blendshape Sync か
//    Shape Changer で扱われているか。扱われていない(missing)ものは、APPLY = true なら Blendshape Sync に足す。
//
// - TARGETS: (アバターのルート名, 服の子の名前の接頭辞)。接頭辞が空なら、素体の prefab(BASE_PREFAB)の直下に無い子のうち
//   ModularAvatarMergeArmature を持つものを服として扱う。
// - BODY_MESHES: <project>/.claude/kisekae/avatar.md の「体のメッシュ」を書く(例: { "Body" })。
//   空なら、アバター直下でオンになっている SkinnedMeshRenderer のうち、服に含まれないものを、シェイプキーの多い順に使う
//   (顔や髪のメッシュも候補に入る)。報告の missing=[名前<-メッシュ] で、どのメッシュから同期するかを確かめてから APPLY する。
// - IGNORE_SHAPES に一致するもの(区切り用の名前など)は数えない。
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Collections.Generic;

// ==== CONFIG ====
string BASE_PREFAB = "";   // avatar.md の「素体の prefab」。空なら、アバターの元の prefab をたどって探す
bool APPLY = false;
var TARGETS = new (string avatar, string prefix)[] {
    ("MyAvatar_ExampleOutfit", ""),
};
string[] BODY_MESHES = { };
System.Func<string, bool> IGNORE_SHAPES = n => n.StartsWith("-") || n.StartsWith("=") || n.Trim() == "";
// ==== /CONFIG ====

var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
System.Func<Transform, bool> hasMA = t => t.GetComponentsInChildren<Component>(true).Any(c => c != null && c.GetType().Name == "ModularAvatarMergeArmature");
System.Func<Transform, Transform, string> relPath = null;
relPath = (root, t) => t == root ? "" : t.parent == root ? t.name : relPath(root, t.parent) + "/" + t.name;
int added = 0, missingTotal = 0, fixedRefs = 0, fixableRefs = 0, brokenRefs = 0;
foreach (var tg in TARGETS)
{
    var av = scene.GetRootGameObjects().FirstOrDefault(g => g.name == tg.avatar);
    if (av == null) { sb.AppendLine("ERROR avatar not found: " + tg.avatar); continue; }
    // 素体の prefab の直下にある子の名前。これに無く Merge Armature を持つ子を服とみなす
    GameObject baseAsset = string.IsNullOrEmpty(BASE_PREFAB) ? null : AssetDatabase.LoadAssetAtPath<GameObject>(BASE_PREFAB);
    if (baseAsset == null)
    {
        // 未指定なら、アバターの元の prefab をたどる。アバターと同じ名前の Variant(着せ替え後に保存したもの)は飛ばす
        baseAsset = PrefabUtility.GetCorrespondingObjectFromSource(av);
        while (baseAsset != null && baseAsset.name == av.name) baseAsset = PrefabUtility.GetCorrespondingObjectFromSource(baseAsset);
    }
    var baseChildren = new System.Collections.Generic.HashSet<string>(baseAsset == null ? new string[0] : baseAsset.transform.Cast<Transform>().Select(c => c.name));
    var outfits = av.transform.Cast<Transform>().Where(t => string.IsNullOrEmpty(tg.prefix)
        ? (hasMA(t) && !baseChildren.Contains(t.name))
        : t.name.StartsWith(tg.prefix)).ToList();
    var bodies = av.transform.Cast<Transform>().Where(t => !outfits.Contains(t) && (BODY_MESHES.Length > 0 || t.gameObject.activeSelf))
        .Select(t => t.GetComponent<SkinnedMeshRenderer>()).Where(s => s != null && s.sharedMesh != null && s.sharedMesh.blendShapeCount > 0)
        .OrderBy(s => BODY_MESHES.Length == 0 ? 0 : (System.Array.IndexOf(BODY_MESHES, s.name) < 0 ? 999 : System.Array.IndexOf(BODY_MESHES, s.name)))
        .ThenByDescending(s => s.sharedMesh.blendShapeCount)
        .Where(s => BODY_MESHES.Length == 0 || BODY_MESHES.Contains(s.name)).ToList();
    var shapeOwner = new Dictionary<string, SkinnedMeshRenderer>();
    foreach (var b in bodies)
        for (int i = 0; i < b.sharedMesh.blendShapeCount; i++)
        {
            var n = b.sharedMesh.GetBlendShapeName(i);
            if (!IGNORE_SHAPES(n) && !shapeOwner.ContainsKey(n)) shapeOwner[n] = b;
        }
    var avPaths = av.GetComponentsInChildren<Transform>(true).Where(t => t != av.transform).Select(t => relPath(av.transform, t)).ToList();
    sb.AppendLine("## " + tg.avatar + ": body meshes = " + string.Join(", ", bodies.Select(b => b.name)) + "; outfits = " + outfits.Count);

    // checks one AvatarObjectReference; returns true if it resolves (after fixing when APPLY)
    System.Func<SerializedProperty, string, bool> checkRef = (refProp, where) =>
    {
        var pathProp = refProp.FindPropertyRelative("referencePath");
        var p = pathProp.stringValue;
        if (string.IsNullOrEmpty(p) || av.transform.Find(p) != null) return true;
        var cand = avPaths.FirstOrDefault(x => string.Equals(x, p, System.StringComparison.OrdinalIgnoreCase));
        if (cand == null) { brokenRefs++; sb.AppendLine("  BROKEN ref '" + p + "' @ " + where); return false; }
        fixableRefs++;
        sb.AppendLine("  fixable ref '" + p + "' -> '" + cand + "' @ " + where);
        if (!APPLY) return false;
        pathProp.stringValue = cand;
        var tgt = refProp.FindPropertyRelative("targetObject");
        if (tgt != null) tgt.objectReferenceValue = av.transform.Find(cand).gameObject;
        fixedRefs++;
        return true;
    };

    foreach (var outfit in outfits)
    {
        var changed = new HashSet<string>();
        foreach (var sc in outfit.GetComponentsInChildren<nadena.dev.modular_avatar.core.ModularAvatarShapeChanger>(true))
        {
            var so = new SerializedObject(sc); var arr = so.FindProperty("m_shapes");
            for (int i = 0; i < arr.arraySize; i++)
            {
                var e = arr.GetArrayElementAtIndex(i);
                var name = e.FindPropertyRelative("ShapeName").stringValue;
                if (checkRef(e.FindPropertyRelative("Object"), "ShapeChanger " + outfit.name + "/" + relPath(outfit, sc.transform) + " " + name)) changed.Add(name);
            }
            if (APPLY) so.ApplyModifiedProperties();
        }
        foreach (var smr in outfit.GetComponentsInChildren<SkinnedMeshRenderer>(true))
        {
            if (smr.sharedMesh == null) continue;
            var sync = smr.GetComponent<nadena.dev.modular_avatar.core.ModularAvatarBlendshapeSync>();
            var synced = new HashSet<string>();
            if (sync != null)
            {
                var so = new SerializedObject(sync); var arr = so.FindProperty("Bindings");
                for (int i = 0; i < arr.arraySize; i++)
                {
                    var e = arr.GetArrayElementAtIndex(i);
                    var bs = e.FindPropertyRelative("Blendshape").stringValue;
                    var lb = e.FindPropertyRelative("LocalBlendshape").stringValue;
                    if (checkRef(e.FindPropertyRelative("ReferenceMesh"), "BlendshapeSync " + outfit.name + "/" + smr.name + " " + bs))
                        synced.Add(string.IsNullOrEmpty(lb) ? bs : lb);
                }
                if (APPLY) so.ApplyModifiedProperties();
            }
            var matches = Enumerable.Range(0, smr.sharedMesh.blendShapeCount).Select(i => smr.sharedMesh.GetBlendShapeName(i)).Where(n => shapeOwner.ContainsKey(n)).ToList();
            var missing = matches.Where(n => !synced.Contains(n) && !changed.Contains(n)).ToList();
            var viaChanger = matches.Where(n => !synced.Contains(n) && changed.Contains(n)).ToList();
            if (missing.Count == 0 && viaChanger.Count == 0) continue;
            missingTotal += missing.Count;
            sb.AppendLine(outfit.name + "/" + smr.name + ": missing=[" + string.Join(",", missing.Select(n => n + "<-" + shapeOwner[n].name)) + "] coveredByShapeChanger=[" + string.Join(",", viaChanger) + "]");
            if (APPLY && missing.Count > 0)
            {
                if (sync == null) sync = Undo.AddComponent<nadena.dev.modular_avatar.core.ModularAvatarBlendshapeSync>(smr.gameObject);
                var so = new SerializedObject(sync); var arr = so.FindProperty("Bindings");
                foreach (var n in missing)
                {
                    var owner = shapeOwner[n];
                    arr.InsertArrayElementAtIndex(arr.arraySize);
                    var e = arr.GetArrayElementAtIndex(arr.arraySize - 1);
                    var refm = e.FindPropertyRelative("ReferenceMesh");
                    refm.FindPropertyRelative("referencePath").stringValue = relPath(av.transform, owner.transform);
                    var tgt = refm.FindPropertyRelative("targetObject");
                    if (tgt != null) tgt.objectReferenceValue = owner.gameObject;
                    e.FindPropertyRelative("Blendshape").stringValue = n;
                    e.FindPropertyRelative("LocalBlendshape").stringValue = "";
                    added++;
                }
                so.ApplyModifiedProperties();
            }
        }
    }
}
if (APPLY && (added > 0 || fixedRefs > 0)) EditorSceneManager.MarkSceneDirty(scene);
sb.AppendLine("refs: fixable " + fixableRefs + ", fixed " + fixedRefs + ", broken " + brokenRefs + " | missing: " + missingTotal + ", added bindings: " + added + (APPLY ? "" : " (APPLY=false)"));
return sb.ToString();
