// uloop execute-dynamic-code --code-file で実行する。targets と outDir を書き換えて使う。
// targets: シーン上のアバター名 -> 色違いの子オブジェクト名の接頭辞。1色ずつオンにして正面から撮る。
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Linq;
using System.Text;
using System.Collections.Generic;
var sb = new StringBuilder();
var scene = EditorSceneManager.GetActiveScene();
string outDir = @"<SCRATCHPAD>\kisekae\shots"; // 書き換える
var targets = new Dictionary<string, string> {
    { "Plum_SoftDay", "Soft_Day_" }, { "Plum_MellowHouse", "Mellow_House_" }, { "Plum_DearWinter", "Dear_Winter_" },
    { "Plum_NamaikiBunny", "NamaikiBunny_" }, { "Plum_VRC_DR_07", "VRC_DR_07_" }, { "Plum_VRC_DR_02", "VRC_DR_02_" },
    { "Plum_SKMZ", "SKMZ_" }, { "Plum_BunnyTre", "BunnyTre_" }, { "Plum_KnitLetter", "knit_Letter_" } };
var roots = scene.GetRootGameObjects();
var saved = roots.ToDictionary(g => g, g => g.activeSelf);
int w = 600, h = 900;
var camGo = new GameObject("__KisekaeCam"); camGo.hideFlags = HideFlags.HideAndDontSave;
var cam = camGo.AddComponent<Camera>();
cam.clearFlags = CameraClearFlags.SolidColor; cam.backgroundColor = new Color(0.86f, 0.87f, 0.9f, 1);
cam.fieldOfView = 20; cam.nearClipPlane = 0.01f; cam.farClipPlane = 50; cam.aspect = (float)w / h;
var rt = new RenderTexture(w, h, 24, RenderTextureFormat.ARGB32); rt.antiAliasing = 8;
var tex = new Texture2D(w, h, TextureFormat.RGB24, false);
try
{
    foreach (var g in roots) if (g.name.StartsWith("Plum") || g.name == "GestureManager") g.SetActive(false);
    foreach (var kv in targets)
    {
        var av = roots.First(g => g.name == kv.Key);
        av.SetActive(true);
        var anim = av.GetComponent<Animator>();
        var head = anim.GetBoneTransform(HumanBodyBones.Head);
        float top = head.position.y + 0.22f;
        float height = top - av.transform.position.y + 0.04f;
        var center = new Vector3(av.transform.position.x, av.transform.position.y + height * 0.5f - 0.02f, av.transform.position.z);
        float dist = height * 0.5f / Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad) * 1.04f;
        // widen for T-pose arms
        float armHalf = 0.75f;
        float distW = armHalf / (Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad) * cam.aspect);
        dist = Mathf.Max(dist, distW);
        camGo.transform.position = center + av.transform.forward * dist;
        camGo.transform.LookAt(center);
        var variants = av.transform.Cast<Transform>().Where(t => t.name.StartsWith(kv.Value)).ToList();
        var vstate = variants.ToDictionary(t => t, t => t.gameObject.activeSelf);
        var dir = System.IO.Path.Combine(outDir, kv.Key);
        System.IO.Directory.CreateDirectory(dir);
        foreach (var v in variants)
        {
            foreach (var o in variants) o.gameObject.SetActive(o == v);
            cam.targetTexture = rt; cam.Render();
            var prev = RenderTexture.active; RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, w, h), 0, 0); tex.Apply();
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

