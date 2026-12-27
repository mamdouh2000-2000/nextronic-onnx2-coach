import json, re, socket, subprocess
from datetime import datetime
from pathlib import Path

def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80)); ip = s.getsockname()[0]; s.close(); return ip
    except Exception:
        return "127.0.0.1"

proc = subprocess.Popen(
    ["cloudflared", "tunnel", "--url", "http://127.0.0.1:8080", "--no-autoupdate"],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
)
pat = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
published = False

try:
    for line in proc.stdout:
        m = pat.search(line)
        if m and not published:
            published = True
            pub = m.group(0)
            Path("live_url.json").write_text(json.dumps({
                "public_url": pub,
                "lan_url": f"http://{lan_ip()}:8080",
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }, indent=2), encoding="utf-8")
            subprocess.run(["git", "add", "live_url.json"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "commit", "-m", "Auto-update Cloudflare live_url.json"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            r = subprocess.run(["git", "push", "origin", "HEAD"], capture_output=True, text=True)
            print("\n============================================================================", flush=True)
            print(f"  [LAN]    Local Dashboard        : http://{lan_ip()}:8080/", flush=True)
            print(f"  [CLOUD]  Public HTTPS Dashboard : {pub}", flush=True)
            print(f"  [GITHUB] GitHub Pages (24/7)    : https://mamdouh2000-2000.github.io/nextronic-onnx2-coach/ ({'SYNCED' if r.returncode == 0 else 'PUSH ERR'})", flush=True)
            print("============================================================================\n", flush=True)
finally:
    proc.terminate()
