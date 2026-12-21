// 色違いを1色ずつオンにして、アバターを正面から撮る。uloop execute-dynamic-code --code-file で実行する。
// スクラッチパッドにコピーし、CONFIG だけを書き換えて使う。
//
// - TARGETS: (アバターのルート名, 色違いの子の名前の接頭辞)。接頭辞が空なら、アバターが prefab のインスタンスのとき、
//   素体の prefab(BASE_PREFAB)の直下に無い子のうち、ModularAvatarMergeArmature を持つものを色違いとして扱う。
// - 撮影の間だけ、シーンの他のアバター(VRCAvatarDescriptor を持つルート)と HIDE_ROOTS をオフにし、最後に元へ戻す。
// - 画角は Humanoid の頭と両手の位置から決める(T ポーズの腕まで入る)。
// - 出力: OUT_DIR/<アバター名>/<子の名前>.png。contact_sheet.py で比較画像にまとめる。
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Collections.Generic;

// ==== CONFIG ====
string BASE_PREFAB = "";   // avatar.md の「素体の prefab」。空なら、アバターの元の prefab をたどって探す
string OUT_DIR = @"<SCRATCHPAD>\kisekae\shots";
var TARGETS = new (string avatar, string prefix)[] {
    ("MyAvatar_ExampleOutfit", ""),
};
string[] HIDE_ROOTS = { };   // avatar.md の「撮影時にオフにするルート」
int W = 600, H = 900;
float FOV = 20f;
// ==== /CONFIG ====

var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
var roots = scene.GetRootGameObjects();
var saved = roots.ToDictionary(g => g, g => g.activeSelf);
System.Func<GameObject, bool> isAvatar = g => g.GetComponents<Component>().Any(c => c != null && c.GetType().Name == "VRCAvatarDescriptor");
System.Func<Transform, bool> hasMA = t => t.GetComponentsInChildren<Component>(true).Any(c => c != null && c.GetType().Name == "ModularAvatarMergeArmature");

var camGo = new GameObject("__KisekaeCam"); camGo.hideFlags = HideFlags.HideAndDontSave;
var cam = camGo.AddComponent<Camera>();
cam.clearFlags = CameraClearFlags.SolidColor; cam.backgroundColor = new Color(0.86f, 0.87f, 0.9f, 1);
cam.fieldOfView = FOV; cam.nearClipPlane = 0.01f; cam.farClipPlane = 50; cam.aspect = (float)W / H;
var rt = new RenderTexture(W, H, 24, RenderTextureFormat.ARGB32); rt.antiAliasing = 8;
var tex = new Texture2D(W, H, TextureFormat.RGB24, false);
try
{
    foreach (var g in roots) if (isAvatar(g) || HIDE_ROOTS.Contains(g.name)) g.SetActive(false);
    foreach (var tg in TARGETS)
    {
        var av = roots.FirstOrDefault(g => g.name == tg.avatar);
        if (av == null) { sb.AppendLine("ERROR avatar not found: " + tg.avatar); continue; }
        av.SetActive(true);
    // 素体の prefab の直下にある子の名前。これに無く Merge Armature を持つ子を服とみなす
    GameObject baseAsset = string.IsNullOrEmpty(BASE_PREFAB) ? null : AssetDatabase.LoadAssetAtPath<GameObject>(BASE_PREFAB);
        if (baseAsset == null)
        {
            // 未指定なら、アバターの元の prefab をたどる。アバターと同じ名前の Variant(着せ替え後に保存したもの)は飛ばす
            baseAsset = PrefabUtility.GetCorrespondingObjectFromSource(av);
            while (baseAsset != null && baseAsset.name == av.name) baseAsset = PrefabUtility.GetCorrespondingObjectFromSource(baseAsset);
        }
    var baseChildren = new System.Collections.Generic.HashSet<string>(baseAsset == null ? new string[0] : baseAsset.transform.Cast<Transform>().Select(c => c.name));
        var variants = av.transform.Cast<Transform>().Where(t => string.IsNullOrEmpty(tg.prefix)
            ? (hasMA(t) && !baseChildren.Contains(t.name))
            : t.name.StartsWith(tg.prefix)).ToList();
        if (variants.Count == 0) { sb.AppendLine("ERROR no variants under " + tg.avatar); av.SetActive(false); continue; }
        var vstate = variants.ToDictionary(t => t, t => t.gameObject.activeSelf);

        var anim = av.GetComponent<Animator>();
        var head = anim != null && anim.isHuman ? anim.GetBoneTransform(HumanBodyBones.Head) : null;
        var lh = anim != null && anim.isHuman ? anim.GetBoneTransform(HumanBodyBones.LeftHand) : null;
        var rh = anim != null && anim.isHuman ? anim.GetBoneTransform(HumanBodyBones.RightHand) : null;
        float baseY = av.transform.position.y;
        float top = head != null ? head.position.y + (head.position.y - baseY) * 0.18f : baseY + 1.6f;
        float height = top - baseY + 0.04f;
        float halfW = lh != null && rh != null ? Vector3.Distance(lh.position, rh.position) * 0.5f + 0.12f : height * 0.5f;
        var center = new Vector3(av.transform.position.x, baseY + height * 0.5f - 0.02f, av.transform.position.z);
        float tan = Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad);
        float dist = Mathf.Max(height * 0.52f / tan, halfW / (tan * cam.aspect));
        camGo.transform.position = center + av.transform.forward * dist;
        camGo.transform.LookAt(center);

        var dir = System.IO.Path.Combine(OUT_DIR, tg.avatar);
        System.IO.Directory.CreateDirectory(dir);
        foreach (var v in variants)
        {
            foreach (var o in variants) o.gameObject.SetActive(o == v);
            cam.targetTexture = rt; cam.Render();
            var prev = RenderTexture.active; RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, W, H), 0, 0); tex.Apply();
            RenderTexture.active = prev; cam.targetTexture = null;
            var path = System.IO.Path.Combine(dir, v.name + ".png");
            System.IO.File.WriteAllBytes(path, tex.EncodeToPNG());
            sb.AppendLine(path);
        }
        foreach (var s in vstate) s.Key.gameObject.SetActive(s.Value);
        av.SetActive(false);
    }
}
finally
{
    foreach (var s in saved) if (s.Key != null) s.Key.SetActive(s.Value);
    Object.DestroyImmediate(camGo); rt.Release(); Object.DestroyImmediate(rt); Object.DestroyImmediate(tex);
}
return sb.ToString();
