import sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import core
tmp = tempfile.mkdtemp(prefix="pi-bench-")
core.STATE_DIR = Path(tmp); core.STATE_PATH = Path(tmp)/"state.json"; core.CACHE_PATH = Path(tmp)/"cache.json"
import app
t0=time.perf_counter()
a=app.PiWorkspaces(); a.withdraw(); a.update()
print("startup", round(time.perf_counter()-t0,3))
deadline=time.time()+8
while time.time()<deadline and not a.workspaces:
    a.update(); time.sleep(0.02)
print("ready", round(time.perf_counter()-t0,3), len(a.workspaces), len(a.sessions))
ws=a.workspaces[0]
a._select(ws.key); a.update()
t=time.perf_counter(); a._cards_ws=None; a._render_sessions(); a.update(); print("build cards ms", round((time.perf_counter()-t)*1000))
times=[]
for i in range(5):
    t=time.perf_counter(); a._render_sessions(); a.update(); times.append((time.perf_counter()-t)*1000)
print("filter ms", [round(x,1) for x in times])
times=[]
for i in range(5):
    t=time.perf_counter(); a._render_workspaces(); a.update(); times.append((time.perf_counter()-t)*1000)
print("workspaces ms", [round(x,1) for x in times])
a.destroy()
