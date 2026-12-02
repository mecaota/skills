// uloop execute-dynamic-code --code-file で実行する。avatars と outfitPrefix を書き換えて使う。
// 服の各メッシュのシェイプキーのうち、素体(Body_base)と同名のものが、BlendshapeSync か ShapeChanger で扱われているかを調べる。
// APPLY=true にすると、扱われていないものに BlendshapeSync を足す。まず false で報告を見てから true で実行する。
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Collections.Generic;
// APPLY: false = report only, true = add missing BlendshapeSync bindings
bool APPLY = false;
var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
var avatars = new[] { "Plum_SoftDay", "Plum_MellowHouse", "Plum_DearWinter", "Plum_NamaikiBunny", "Plum_VRC_DR_07", "Plum_VRC_DR_02", "Plum_SKMZ", "Plum_BunnyTre", "Plum_KnitLetter" };
var outfitPrefix = new[] { "Soft_Day_", "Mellow_House_", "Dear_Winter_", "NamaikiBunny_", "VRC_DR_07_", "VRC_DR_02_", "SKMZ_", "BunnyTre_", "knit_Letter_" };
int added = 0;
for (int ai = 0; ai < avatars.Length; ai++)
{
    var av = scene.GetRootGameObjects().First(g => g.name == avatars[ai]);
    var body = av.transform.Find("Body_base").GetComponent<SkinnedMeshRenderer>();
    var bodyShapes = new HashSet<string>(Enumerable.Range(0, body.sharedMesh.blendShapeCount).Select(i => body.sharedMesh.GetBlendShapeName(i)).Where(n => !n.StartsWith("-")));
    foreach (Transform outfit in av.transform)
    {
        if (!outfit.name.StartsWith(outfitPrefix[ai])) continue;
        // body shapes changed by shape changers anywhere in this outfit
        var changed = new HashSet<string>();
        foreach (var sc in outfit.GetComponentsInChildren<nadena.dev.modular_avatar.core.ModularAvatarShapeChanger>(true))
        {
            var so = new SerializedObject(sc); var arr = so.FindProperty("m_shapes");
            for (int i = 0; i < arr.arraySize; i++) changed.Add(arr.GetArrayElementAtIndex(i).FindPropertyRelative("ShapeName").stringValue);
        }
        foreach (var smr in outfit.GetComponentsInChildren<SkinnedMeshRenderer>(true))
        {
            if (smr.sharedMesh == null) continue;
            var local = Enumerable.Range(0, smr.sharedMesh.blendShapeCount).Select(i => smr.sharedMesh.GetBlendShapeName(i)).ToList();
            var matches = local.Where(n => bodyShapes.Contains(n)).ToList();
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
            sb.AppendLine(avatars[ai] + "/" + outfit.name + "/" + smr.name + ": missing=[" + string.Join(",", missing) + "] coveredByShapeChanger=[" + string.Join(",", viaChanger) + "]");
            if (APPLY && missing.Count > 0)
            {
                if (sync == null) sync = Undo.AddComponent<nadena.dev.modular_avatar.core.ModularAvatarBlendshapeSync>(smr.gameObject);
                var so = new SerializedObject(sync); var arr = so.FindProperty("Bindings");
                foreach (var n in missing)
                {
                    arr.InsertArrayElementAtIndex(arr.arraySize);
                    var e = arr.GetArrayElementAtIndex(arr.arraySize - 1);
                    e.FindPropertyRelative("ReferenceMesh").FindPropertyRelative("referencePath").stringValue = "Body_base";
                    var tgt = e.FindPropertyRelative("ReferenceMesh").FindPropertyRelative("targetObject");
                    if (tgt != null) tgt.objectReferenceValue = body.gameObject;
                    e.FindPropertyRelative("Blendshape").stringValue = n;
                    e.FindPropertyRelative("LocalBlendshape").stringValue = "";
                    added++;
                }
                so.ApplyModifiedProperties();
            }
        }
    }
}
if (APPLY) EditorSceneManager.MarkSceneDirty(scene);
sb.AppendLine("added bindings: " + added);
return sb.ToString();

