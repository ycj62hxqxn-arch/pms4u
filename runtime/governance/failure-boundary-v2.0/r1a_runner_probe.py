import json, os, platform, socket, time, urllib.request
from pathlib import Path

out=Path(os.environ["R1A_OUT"])
out.mkdir(parents=True,exist_ok=True)

data={
  "runner_name":os.environ.get("RUNNER_NAME"),
  "runner_os":os.environ.get("RUNNER_OS"),
  "runner_arch":os.environ.get("RUNNER_ARCH"),
  "github_run_id":os.environ.get("GITHUB_RUN_ID"),
  "github_run_attempt":os.environ.get("GITHUB_RUN_ATTEMPT"),
  "github_job":os.environ.get("GITHUB_JOB"),
  "hostname":socket.gethostname(),
  "platform":platform.platform(),
}

try:
    with urllib.request.urlopen("https://api.ipify.org?format=json",timeout=10) as r:
        data["egress_ip"]=json.loads(r.read().decode())["ip"]
except Exception as e:
    data["egress_ip_error"]=f"{type(e).__name__}: {e}"

host="aws-0-eu-central-1.pooler.supabase.com"
samples=[]
try:
    for _ in range(5):
        t0=time.perf_counter()
        s=socket.create_connection((host,5432),timeout=8)
        samples.append((time.perf_counter()-t0)*1000)
        s.close()
    data["supabase_tcp_ms"]=samples
    data["supabase_tcp_median_ms"]=sorted(samples)[len(samples)//2]
except Exception as e:
    data["supabase_tcp_error"]=f"{type(e).__name__}: {e}"

(out/"runner_probe.json").write_text(json.dumps(data,indent=2,sort_keys=True))
print(json.dumps(data,indent=2,sort_keys=True))
print("R1A_RUNNER_PROBE=PASS")
