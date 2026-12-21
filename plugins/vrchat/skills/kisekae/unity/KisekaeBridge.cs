// KisekaeBridge: Claude Code の kisekae スキルが、起動中の Unity Editor を操作するための小さな受け口。
// <Project>/Temp/KisekaeBridge/requests/*.json を監視し、結果を responses/<id>.json に書く。
// Unity 2022.3 (VRChat SDK) を想定。Modular Avatar はリフレクションで呼ぶので、無くてもコンパイルは通る。
#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace Mecaota.Kisekae
{
    [Serializable]
    public class KisekaeRequest
    {
        public string id;
        public string cmd;
        public string avatar;      // シーン上のアバターのルート名 (例: MyAvatar)
        public string target;      // 対象オブジェクトのパス (avatar からの相対 or シーンのフルパス)
        public string prefab;      // Assets/... の prefab パス
        public string name;        // 配置後の名前
        public string folder;      // Assets/... のフォルダー
        public string filter;      // AssetDatabase.FindAssets のフィルター
        public string outPath;     // スクショの出力先 (絶対パス)
        public string[] paths;     // 複数パス (unitypackage, 対象オブジェクト, マテリアル)
        public string[] from;      // swapMaterials: 置換元マテリアル名
        public string[] to;        // swapMaterials: 置換先マテリアルパス
        public bool active = true;
        public bool setupOutfit = true;
        public float scale = 1f;   // place: 他の素体用の衣装を流用するときの倍率 (Setup Outfit の前に掛ける)
        public int width = 768;
        public int height = 1024;
        public float yaw = 0f;     // スクショのカメラ方向 (0 = 正面)
        public int depth = 2;
    }

    [Serializable]
    public class KisekaeResponse
    {
        public string id;
        public bool ok;
        public string error;
        public string[] lines = new string[0];
    }

    [InitializeOnLoad]
    public static class KisekaeBridge
    {
        static readonly string Root = Path.GetFullPath(Path.Combine(Application.dataPath, "..", "Temp", "KisekaeBridge"));
        static readonly string ReqDir = Path.Combine(Root, "requests");
        static readonly string ResDir = Path.Combine(Root, "responses");
        const string PendingImportKey = "KisekaeBridge.PendingImport";
        static double _next;

        static KisekaeBridge()
        {
            Directory.CreateDirectory(ReqDir);
            Directory.CreateDirectory(ResDir);
            File.WriteAllText(Path.Combine(Root, "alive.txt"), DateTime.Now.ToString("o"));
            EditorApplication.update += Poll;
            AssetDatabase.importPackageCompleted += n => FinishImport(true, n, null);
            AssetDatabase.importPackageFailed += (n, e) => FinishImport(false, n, e);
            AssetDatabase.importPackageCancelled += n => FinishImport(false, n, "cancelled");
            // ドメインリロードをまたいだインポートは、ここで完了扱いにする
            var pending = SessionState.GetString(PendingImportKey, "");
            if (!string.IsNullOrEmpty(pending))
                EditorApplication.delayCall += () => { if (SessionState.GetString(PendingImportKey, "") == pending) FinishImport(true, "(after domain reload)", null); };
        }

        static void Poll()
        {
            if (EditorApplication.timeSinceStartup < _next) return;
            _next = EditorApplication.timeSinceStartup + 0.3;
            if (EditorApplication.isCompiling || EditorApplication.isUpdating) return;
            if (!string.IsNullOrEmpty(SessionState.GetString(PendingImportKey, ""))) return; // インポート中は次を受けない
            string file;
            try { file = Directory.GetFiles(ReqDir, "*.json").OrderBy(f => File.GetCreationTimeUtc(f)).FirstOrDefault(); }
            catch { return; }
            if (file == null) return;
            KisekaeRequest req;
            try { req = JsonUtility.FromJson<KisekaeRequest>(File.ReadAllText(file)); }
            catch (Exception e) { TryDelete(file); Write(new KisekaeResponse { id = Path.GetFileNameWithoutExtension(file), ok = false, error = "bad json: " + e.Message }); return; }
            TryDelete(file);
            // id は応答のファイル名になるので、パスになる文字を許さない
            if (string.IsNullOrEmpty(req.id) || !req.id.All(c => char.IsLetterOrDigit(c) || c == '-' || c == '_'))
                req.id = Path.GetFileNameWithoutExtension(file);
            var res = new KisekaeResponse { id = req.id, ok = true };
            try
            {
                var lines = Dispatch(req);
                if (lines == null) return; // 非同期 (import)。完了時に書く
                res.lines = lines.ToArray();
            }
            catch (Exception e) { res.ok = false; res.error = e.GetType().Name + ": " + e.Message; Debug.LogException(e); }
            Write(res);
        }

        static List<string> Dispatch(KisekaeRequest r)
        {
            switch (r.cmd)
            {
                case "ping": return new List<string> { "pong", Application.unityVersion, EditorSceneManager.GetActiveScene().path };
                case "import": return Import(r);
                case "hierarchy": return Hierarchy(r);
                case "findAssets": return FindAssets(r);
                case "place": return Place(r);
                case "spawn": return Spawn(r);
                case "setActive": return SetActive(r);
                case "delete": return Delete(r);
                case "materials": return Materials(r);
                case "swapMaterials": return SwapMaterials(r);
                case "screenshot": return Screenshot(r);
                case "saveScene": EditorSceneManager.SaveOpenScenes(); return new List<string> { "saved" };
                default: throw new Exception("unknown cmd: " + r.cmd);
            }
        }

        // ---- import ----
        static List<string> Import(KisekaeRequest r)
        {
            if (r.paths == null || r.paths.Length != 1) throw new Exception("import takes exactly one path (send one request per package)");
            var p = r.paths[0];
            if (!File.Exists(p)) throw new Exception("not found: " + p);
            SessionState.SetString(PendingImportKey, r.id);
            try { AssetDatabase.ImportPackage(p, false); }
            catch { SessionState.EraseString(PendingImportKey); throw; } // 残ると、以後の要求を受けなくなる
            return null;
        }

        static void FinishImport(bool ok, string name, string err)
        {
            var id = SessionState.GetString(PendingImportKey, "");
            if (string.IsNullOrEmpty(id)) return;
            SessionState.EraseString(PendingImportKey);
            Write(new KisekaeResponse { id = id, ok = ok, error = err, lines = new[] { name } });
        }

        // ---- scene ----
        static GameObject FindAvatar(string avatar)
        {
            var scene = EditorSceneManager.GetActiveScene();
            var go = scene.GetRootGameObjects().FirstOrDefault(g => g.name == avatar);
            if (go == null) throw new Exception("avatar root not found in active scene: " + avatar);
            return go;
        }

        static GameObject Resolve(KisekaeRequest r, string path)
        {
            if (!string.IsNullOrEmpty(r.avatar))
            {
                var av = FindAvatar(r.avatar);
                if (string.IsNullOrEmpty(path) || path == r.avatar) return av;
                var t = av.transform.Find(path);
                if (t != null) return t.gameObject;
            }
            foreach (var root in EditorSceneManager.GetActiveScene().GetRootGameObjects())
            {
                if (root.name == path) return root;
                var slash = path.IndexOf('/');
                if (slash > 0 && root.name == path.Substring(0, slash))
                {
                    var t = root.transform.Find(path.Substring(slash + 1));
                    if (t != null) return t.gameObject;
                }
            }
            throw new Exception("object not found: " + path);
        }

        static List<string> Hierarchy(KisekaeRequest r)
        {
            var lines = new List<string>();
            IEnumerable<Transform> roots = string.IsNullOrEmpty(r.avatar)
                ? EditorSceneManager.GetActiveScene().GetRootGameObjects().Select(g => g.transform)
                : new[] { FindAvatar(r.avatar).transform };
            foreach (var t in roots) Walk(t, 0, Math.Max(0, r.depth), lines);
            return lines;
        }

        static void Walk(Transform t, int d, int max, List<string> lines)
        {
            var src = PrefabUtility.GetCorrespondingObjectFromSource(t.gameObject);
            var tag = src != null && PrefabUtility.IsAnyPrefabInstanceRoot(t.gameObject) ? "  [prefab:" + AssetDatabase.GetAssetPath(src) + "]" : "";
            lines.Add(new string(' ', d * 2) + (t.gameObject.activeSelf ? "" : "(off) ") + t.name + tag);
            if (d >= max) return;
            foreach (Transform c in t) Walk(c, d + 1, max, lines);
        }

        static List<string> FindAssets(KisekaeRequest r)
        {
            var folders = string.IsNullOrEmpty(r.folder) ? null : new[] { r.folder };
            return AssetDatabase.FindAssets(r.filter ?? "", folders).Select(AssetDatabase.GUIDToAssetPath).Distinct().OrderBy(s => s).ToList();
        }

        static List<string> Place(KisekaeRequest r)
        {
            var av = FindAvatar(r.avatar);
            var asset = AssetDatabase.LoadAssetAtPath<GameObject>(r.prefab);
            if (asset == null) throw new Exception("prefab not found: " + r.prefab);
            var parent = string.IsNullOrEmpty(r.target) ? av.transform : Resolve(r, r.target).transform;
            var go = (GameObject)PrefabUtility.InstantiatePrefab(asset, parent);
            Undo.RegisterCreatedObjectUndo(go, "Kisekae place");
            if (!string.IsNullOrEmpty(r.name)) go.name = r.name;
            go.transform.localPosition = Vector3.zero;
            go.transform.localRotation = Quaternion.identity;
            if (r.scale > 0f && !Mathf.Approximately(r.scale, 1f)) go.transform.localScale *= r.scale; // prefab のルートの倍率を残す
            var lines = new List<string> { "placed: " + PathOf(go.transform) + " scale=" + go.transform.localScale.x.ToString("0.####") };
            if (r.setupOutfit)
            {
                if (HasMergeArmature(go)) lines.Add("setupOutfit: skipped (already has ModularAvatarMergeArmature)");
                else lines.Add("setupOutfit: " + RunSetupOutfit(go));
            }
            go.SetActive(r.active);
            EditorSceneManager.MarkSceneDirty(go.scene);
            return lines;
        }

        // アバターの prefab (素体) をシーンのルートに新しく置く。衣装ごとにアバターを複製する運用向け
        static List<string> Spawn(KisekaeRequest r)
        {
            var asset = AssetDatabase.LoadAssetAtPath<GameObject>(r.prefab);
            if (asset == null) throw new Exception("prefab not found: " + r.prefab);
            if (EditorSceneManager.GetActiveScene().GetRootGameObjects().Any(g => g.name == r.name))
                throw new Exception("already exists in scene root: " + r.name);
            var go = (GameObject)PrefabUtility.InstantiatePrefab(asset, EditorSceneManager.GetActiveScene());
            Undo.RegisterCreatedObjectUndo(go, "Kisekae spawn");
            if (!string.IsNullOrEmpty(r.name)) go.name = r.name;
            go.SetActive(r.active);
            EditorSceneManager.MarkSceneDirty(go.scene);
            return new List<string> { "spawned: " + go.name };
        }

        static bool HasMergeArmature(GameObject go) =>
            go.GetComponentsInChildren<Component>(true).Any(c => c != null && c.GetType().Name == "ModularAvatarMergeArmature");

        static string RunSetupOutfit(GameObject go)
        {
            var type = AppDomain.CurrentDomain.GetAssemblies()
                .Select(a => a.GetType("nadena.dev.modular_avatar.core.editor.SetupOutfit", false))
                .FirstOrDefault(t => t != null);
            if (type == null) return "skipped (Modular Avatar not found)";
            var m = type.GetMethod("SetupOutfitUI", BindingFlags.Public | BindingFlags.Static);
            if (m == null) return "skipped (SetupOutfitUI not found)";
            m.Invoke(null, new object[] { go });
            return HasMergeArmature(go) ? "ok" : "ran, but no MergeArmature was added (check the MA error window)";
        }

        static List<string> SetActive(KisekaeRequest r)
        {
            var lines = new List<string>();
            foreach (var p in r.paths ?? new string[0])
            {
                var go = Resolve(r, p);
                Undo.RecordObject(go, "Kisekae setActive");
                go.SetActive(r.active);
                lines.Add((r.active ? "on: " : "off: ") + PathOf(go.transform));
                EditorSceneManager.MarkSceneDirty(go.scene);
            }
            return lines;
        }

        static List<string> Delete(KisekaeRequest r)
        {
            var lines = new List<string>();
            foreach (var p in r.paths ?? new string[0])
            {
                var go = Resolve(r, p);
                lines.Add("deleted: " + PathOf(go.transform));
                Undo.DestroyObjectImmediate(go);
            }
            return lines;
        }

        static List<string> Materials(KisekaeRequest r)
        {
            var go = Resolve(r, r.target);
            var lines = new List<string>();
            foreach (var rend in go.GetComponentsInChildren<Renderer>(true))
            {
                var mats = rend.sharedMaterials.Select(m => m == null ? "(null)" : m.name + " <" + AssetDatabase.GetAssetPath(m) + ">");
                lines.Add(PathOf(rend.transform) + " : " + string.Join(" | ", mats));
            }
            return lines;
        }

        // from[i] (マテリアル名) を to[i] (マテリアルのパス) に差し替える
        static List<string> SwapMaterials(KisekaeRequest r)
        {
            var go = Resolve(r, r.target);
            if (r.from == null || r.to == null || r.from.Length != r.to.Length) throw new Exception("from/to length mismatch");
            var map = new Dictionary<string, Material>();
            for (int i = 0; i < r.from.Length; i++)
            {
                var m = AssetDatabase.LoadAssetAtPath<Material>(r.to[i]);
                if (m == null) throw new Exception("material not found: " + r.to[i]);
                map[r.from[i]] = m;
            }
            int n = 0;
            foreach (var rend in go.GetComponentsInChildren<Renderer>(true))
            {
                var mats = rend.sharedMaterials;
                bool changed = false;
                for (int i = 0; i < mats.Length; i++)
                    if (mats[i] != null && map.TryGetValue(mats[i].name, out var nm)) { mats[i] = nm; changed = true; n++; }
                if (changed) { Undo.RecordObject(rend, "Kisekae swap"); rend.sharedMaterials = mats; }
            }
            EditorSceneManager.MarkSceneDirty(go.scene);
            return new List<string> { "swapped slots: " + n };
        }

        // ---- screenshot ----
        static List<string> Screenshot(KisekaeRequest r)
        {
            var av = FindAvatar(r.avatar);
            var rends = av.GetComponentsInChildren<Renderer>(false).Where(x => x.enabled && !(x is ParticleSystemRenderer)).ToArray();
            if (rends.Length == 0) throw new Exception("no visible renderers under " + r.avatar);
            var b = rends[0].bounds;
            foreach (var x in rends) b.Encapsulate(x.bounds);

            var camGo = new GameObject("__KisekaeCam") { hideFlags = HideFlags.HideAndDontSave };
            GameObject lightGo = null;
            var rt = new RenderTexture(r.width, r.height, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            try
            {
                var cam = camGo.AddComponent<Camera>();
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = new Color(0.82f, 0.84f, 0.88f, 1f);
                cam.fieldOfView = 25f;
                cam.nearClipPlane = 0.01f;
                cam.farClipPlane = 100f;
                cam.aspect = (float)r.width / r.height;
                var fwd = Quaternion.Euler(0, r.yaw, 0) * av.transform.forward;
                float h = b.size.y, w = Mathf.Max(b.size.x, b.size.z);
                float distV = h * 0.55f / Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad);
                float distH = w * 0.55f / (Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad) * cam.aspect);
                var center = b.center;
                camGo.transform.position = center + fwd * Mathf.Max(distV, distH);
                camGo.transform.LookAt(center);

                if (!UnityEngine.Object.FindObjectsOfType<Light>().Any(l => l.isActiveAndEnabled && l.type == LightType.Directional))
                {
                    lightGo = new GameObject("__KisekaeLight") { hideFlags = HideFlags.HideAndDontSave };
                    var l = lightGo.AddComponent<Light>();
                    l.type = LightType.Directional;
                    l.intensity = 1f;
                    lightGo.transform.rotation = Quaternion.LookRotation(-fwd + Vector3.down * 0.5f);
                }

                cam.targetTexture = rt;
                cam.Render();
                var prev = RenderTexture.active;
                RenderTexture.active = rt;
                var tex = new Texture2D(r.width, r.height, TextureFormat.RGB24, false);
                tex.ReadPixels(new Rect(0, 0, r.width, r.height), 0, 0);
                tex.Apply();
                RenderTexture.active = prev;
                Directory.CreateDirectory(Path.GetDirectoryName(r.outPath));
                File.WriteAllBytes(r.outPath, tex.EncodeToPNG());
                UnityEngine.Object.DestroyImmediate(tex);
                cam.targetTexture = null;
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(camGo);
                if (lightGo != null) UnityEngine.Object.DestroyImmediate(lightGo);
                rt.Release();
                UnityEngine.Object.DestroyImmediate(rt);
            }
            return new List<string> { r.outPath };
        }

        // ---- util ----
        static string PathOf(Transform t) => t.parent == null ? t.name : PathOf(t.parent) + "/" + t.name;

        static void Write(KisekaeResponse res)
        {
            Directory.CreateDirectory(ResDir);
            var tmp = Path.Combine(ResDir, res.id + ".tmp");
            File.WriteAllText(tmp, JsonUtility.ToJson(res, true));
            var dst = Path.Combine(ResDir, res.id + ".json");
            if (File.Exists(dst)) File.Delete(dst);
            File.Move(tmp, dst);
        }

        static void TryDelete(string f) { try { File.Delete(f); } catch { } }
    }
}
#endif
