// 服のボーンが、素体のボーンと正しく対応しているかを調べる。uloop execute-dynamic-code --code-file で実行する。読むだけ。
// スクラッチパッドにコピーし、CONFIG だけを書き換えて使う。
//
// Modular Avatar の Merge Armature は、服のボーンを、prefix / suffix を除いた名前で、親から順に素体のボーンと対応させる。
// 同じやり方で対応を作り、次を報告する。
// - mergeTarget(素体のアーマチュア)の参照先が実在するか
// - 素体の主な Humanoid ボーンのうち、服側に対応するものがあるか(matched / 素体の主なボーン数)
// - 対応しなかった服のボーンのうち、区切りや大文字・小文字、Left/Right と L/R の違いを無視すると素体のどれかのボーンと
//   同じ名前になるもの(SUSPECT)。命名の違い(UpperArm_L と UpperArm.L など)や、階層の違いの疑い
// - 対応したボーンどうしの位置のずれ(エディター上、統合前)。倍率の間違いやポーズの違いの疑い。POS_TOLERANCE を超えたものを出す
// 服独自のボーン(揺れもの、アクセサリーなど)が対応しないのは正常なので、数だけ出す。
//
// - TARGETS: (アバターのルート名, 服の子の名前の接頭辞)。接頭辞が空なら、素体の prefab(BASE_PREFAB)の直下に無い子のうち
//   ModularAvatarMergeArmature を持つものを服として扱う。
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Collections.Generic;

// ==== CONFIG ====
string BASE_PREFAB = "";   // avatar.md の「素体の prefab」。空なら、アバターの元の prefab をたどって探す
var TARGETS = new (string avatar, string prefix)[] {
    ("MyAvatar_ExampleOutfit", ""),
};
float POS_TOLERANCE = 0.02f;   // メートル
// ==== /CONFIG ====

var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
// 名前の比較用: 小文字にし、区切り(. _ - 空白)を除き、Left/Right を L/R にそろえる
System.Func<string, string> norm = n => Regex.Replace(Regex.Replace(n.ToLowerInvariant(), "left", "l"), "right", "r").Replace(".", "").Replace("_", "").Replace("-", "").Replace(" ", "");
System.Func<Transform, bool> hasMA = t => t.GetComponentsInChildren<nadena.dev.modular_avatar.core.ModularAvatarMergeArmature>(true).Length > 0;
int suspects = 0, offsets = 0, unresolved = 0;
foreach (var tg in TARGETS)
{
    var av = scene.GetRootGameObjects().FirstOrDefault(g => g.name == tg.avatar);
    if (av == null) { sb.AppendLine("ERROR avatar not found: " + tg.avatar); continue; }
    var anim = av.GetComponent<Animator>();
    var majorBones = new[] { HumanBodyBones.Hips, HumanBodyBones.Spine, HumanBodyBones.Chest, HumanBodyBones.Neck, HumanBodyBones.Head,
        HumanBodyBones.LeftUpperArm, HumanBodyBones.RightUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.RightLowerArm,
        HumanBodyBones.LeftHand, HumanBodyBones.RightHand, HumanBodyBones.LeftUpperLeg, HumanBodyBones.RightUpperLeg,
        HumanBodyBones.LeftLowerLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.LeftFoot, HumanBodyBones.RightFoot }
        .Select(b => anim != null && anim.isHuman ? anim.GetBoneTransform(b) : null).Where(t => t != null).ToList();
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
    sb.AppendLine("## " + tg.avatar + ": outfits = " + outfits.Count);
    foreach (var outfit in outfits)
    {
        foreach (var ma in outfit.GetComponentsInChildren<nadena.dev.modular_avatar.core.ModularAvatarMergeArmature>(true))
        {
            var so = new SerializedObject(ma);
            var targetPath = so.FindProperty("mergeTarget").FindPropertyRelative("referencePath").stringValue;
            var prefix = so.FindProperty("prefix")?.stringValue ?? "";
            var suffix = so.FindProperty("suffix")?.stringValue ?? "";
            var target = string.IsNullOrEmpty(targetPath) ? null : av.transform.Find(targetPath);
            if (target == null) { unresolved++; sb.AppendLine("  " + outfit.name + "/" + ma.name + ": UNRESOLVED mergeTarget '" + targetPath + "'"); continue; }
            System.Func<string, string> strip = n =>
            {
                if (prefix != "" && n.StartsWith(prefix)) n = n.Substring(prefix.Length);
                if (suffix != "" && n.EndsWith(suffix)) n = n.Substring(0, n.Length - suffix.Length);
                return n;
            };
            var map = new Dictionary<Transform, Transform> { { ma.transform, target } };
            var unmatched = new List<Transform>();
            var queue = new Queue<Transform>(); queue.Enqueue(ma.transform);
            while (queue.Count > 0)
            {
                var o = queue.Dequeue();
                map.TryGetValue(o, out var a);
                foreach (Transform c in o)
                {
                    if (c.GetComponent<SkinnedMeshRenderer>() != null) continue;
                    var ac = a == null ? null : a.Find(strip(c.name));
                    if (ac != null) map[c] = ac; else unmatched.Add(c);
                    queue.Enqueue(c);
                }
            }
            int majorMatched = majorBones.Count(b => map.ContainsValue(b));
            var avatarNorm = new HashSet<string>(target.GetComponentsInChildren<Transform>(true).Select(t => norm(t.name)));
            var sus = unmatched.Where(u => avatarNorm.Contains(norm(strip(u.name)))).ToList();
            var off = map.Where(kv => kv.Key != ma.transform).Select(kv => (o: kv.Key, a: kv.Value, d: Vector3.Distance(kv.Key.position, kv.Value.position)))
                .Where(x => x.d > POS_TOLERANCE).OrderByDescending(x => x.d).ToList();
            suspects += sus.Count; offsets += off.Count;
            sb.AppendLine("  " + outfit.name + "/" + ma.name + " -> " + targetPath + (prefix + suffix != "" ? " (prefix '" + prefix + "', suffix '" + suffix + "')" : "")
                + ": matched " + (map.Count - 1) + ", major " + majorMatched + "/" + majorBones.Count + ", outfit-only " + unmatched.Count
                + (sus.Count > 0 ? ", SUSPECT " + sus.Count : "") + (off.Count > 0 ? ", OFFSET " + off.Count : ""));
            foreach (var u in sus.Take(10)) sb.AppendLine("    SUSPECT " + u.name + " (parent " + u.parent.name + " -> " + (map.TryGetValue(u.parent, out var ap) ? ap.name : "?") + ")");
            foreach (var x in off.Take(5)) sb.AppendLine("    OFFSET " + x.o.name + " -> " + x.a.name + " " + x.d.ToString("0.000") + "m");
        }
    }
}
sb.AppendLine("unresolved " + unresolved + ", suspect " + suspects + ", offset " + offsets);
return sb.ToString();
