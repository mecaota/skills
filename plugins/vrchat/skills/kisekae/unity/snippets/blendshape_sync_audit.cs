// 服のメッシュのシェイプキーのうち、素体のメッシュと同名のものが、MA の Blendshape Sync か Shape Changer で
// 扱われているかを調べる。uloop execute-dynamic-code --code-file で実行する。
// スクラッチパッドにコピーし、CONFIG だけを書き換えて使う。まず APPLY = false で報告を見てから、true で実行する。
//
// - TARGETS: (アバターのルート名, 服の子の名前の接頭辞)。接頭辞が空なら、後から足した子(added override)のうち
//   ModularAvatarMergeArmature を持つものを服として扱う。
// - 素体のメッシュ: <project>/.claude/kisekae/avatar.md の「体のメッシュ」を BODY_MESHES に書く(例: { "Body" })。
//   空なら、アバター直下でオンになっている SkinnedMeshRenderer のうち、服に含まれないものを、シェイプキーの多い順に使う
//   (顔や髪のメッシュも候補に入る)。報告の missing=[名前<-メッシュ] で、どのメッシュから同期するかを確かめてから APPLY する。
// - IGNORE_SHAPES に一致するもの(区切り用の名前など)は数えない。
// - 扱われていない(missing)ものがあり APPLY = true なら、そのメッシュの Blendshape Sync に足す(無ければ付ける)。
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Collections.Generic;

// ==== CONFIG ====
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
relPath = (root, t) => t.parent == root ? t.name : relPath(root, t.parent) + "/" + t.name;
int added = 0, missingTotal = 0;
foreach (var tg in TARGETS)
{
    var av = scene.GetRootGameObjects().FirstOrDefault(g => g.name == tg.avatar);
    if (av == null) { sb.AppendLine("ERROR avatar not found: " + tg.avatar); continue; }
    var outfits = av.transform.Cast<Transform>().Where(t => string.IsNullOrEmpty(tg.prefix)
        ? (PrefabUtility.IsAddedGameObjectOverride(t.gameObject) && hasMA(t))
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
    sb.AppendLine("## " + tg.avatar + ": body meshes = " + string.Join(", ", bodies.Select(b => b.name)) + "; outfits = " + outfits.Count);
    foreach (var outfit in outfits)
    {
        var changed = new HashSet<string>();
        foreach (var sc in outfit.GetComponentsInChildren<nadena.dev.modular_avatar.core.ModularAvatarShapeChanger>(true))
        {
            var so = new SerializedObject(sc); var arr = so.FindProperty("m_shapes");
            for (int i = 0; i < arr.arraySize; i++) changed.Add(arr.GetArrayElementAtIndex(i).FindPropertyRelative("ShapeName").stringValue);
        }
        foreach (var smr in outfit.GetComponentsInChildren<SkinnedMeshRenderer>(true))
        {
            if (smr.sharedMesh == null) continue;
            var matches = Enumerable.Range(0, smr.sharedMesh.blendShapeCount).Select(i => smr.sharedMesh.GetBlendShapeName(i)).Where(n => shapeOwner.ContainsKey(n)).ToList();
            if (matches.Count == 0) continue;
            var sync = smr.GetComponent<nadena.dev.modular_avatar.core.ModularAvatarBlendshapeSync>();
            var synced = new HashSet<string>();
            if (sync != null)
            {
                var so = new SerializedObject(sync); var arr = so.FindProperty("Bindings");
                for (int i = 0; i < arr.arraySize; i++)
                {
                    var e = arr.GetArrayElementAtIndex(i);
                    var lb = e.FindPropertyRelative("LocalBlendshape").stringValue;
                    synced.Add(string.IsNullOrEmpty(lb) ? e.FindPropertyRelative("Blendshape").stringValue : lb);
                }
            }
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
if (APPLY && added > 0) EditorSceneManager.MarkSceneDirty(scene);
sb.AppendLine("missing: " + missingTotal + ", added bindings: " + added + (APPLY ? "" : " (APPLY=false)"));
return sb.ToString();
