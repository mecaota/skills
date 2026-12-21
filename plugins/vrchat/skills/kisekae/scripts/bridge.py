"""Send one command to KisekaeBridge (Unity Editor) and wait for the response.

usage:
  python -I bridge.py <ProjectPath> '<json request without id>' [--timeout SEC]
example:
  python -I bridge.py C:/Unity/MyAvatarProject '{"cmd":"hierarchy","avatar":"MyAvatar","depth":1}'
Prints the response JSON. Exit 0 if ok, 1 if the bridge reported an error, 2 on timeout.
"""
import json
import os
import sys
import time
import uuid


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    timeout = 120.0
    if "--timeout" in args:
        i = args.index("--timeout")
        timeout = float(args[i + 1])
        del args[i:i + 2]
    project, payload = args[0], json.loads(args[1])
    root = os.path.join(project, "Temp", "KisekaeBridge")
    req_dir, res_dir = os.path.join(root, "requests"), os.path.join(root, "responses")
    if not os.path.isdir(req_dir):
        print(json.dumps({"ok": False, "error": "bridge not running (Temp/KisekaeBridge missing). Is KisekaeBridge.cs installed and compiled?"}))
        sys.exit(2)
    rid = payload.get("id") or uuid.uuid4().hex[:12]
    payload["id"] = rid
    tmp = os.path.join(req_dir, rid + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(req_dir, rid + ".json"))
    res_path = os.path.join(res_dir, rid + ".json")
    end = time.time() + timeout
    while time.time() < end:
        if os.path.exists(res_path):
            time.sleep(0.05)
            with open(res_path, encoding="utf-8-sig") as f:
                res = json.load(f)
            os.remove(res_path)
            print(json.dumps(res, ensure_ascii=False, indent=1))
            sys.exit(0 if res.get("ok") else 1)
        time.sleep(0.25)
    # 残すと Unity が後から実行し、送り直しと二重になるので取り消す
    try:
        os.remove(os.path.join(req_dir, rid + ".json"))
        error = "timeout (request cancelled; is the Unity window focused / not busy?)"
    except FileNotFoundError:
        error = "timeout (Unity already took the request and may still finish it; check the scene before retrying)"
    print(json.dumps({"ok": False, "id": rid, "error": error}))
    sys.exit(2)


if __name__ == "__main__":
    main()
