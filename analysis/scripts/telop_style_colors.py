import re, subprocess, sys, json
import numpy as np
from concurrent.futures import ThreadPoolExecutor
VID, TXT, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
pat = re.compile(r"\[(\d+):(\d+\.\d+) - (\d+):(\d+\.\d+)\] (.*)")
lines = []
for raw in open(TXT, encoding="utf-8-sig"):
    m = pat.match(raw.strip())
    if m:
        s = int(m[1])*60+float(m[2]); e = int(m[3])*60+float(m[4])
        lines.append((s, e, m[5]))
W, H = 480, 270
def grab(i):
    s, e, t = lines[i]
    mid = (s+e)/2
    p = subprocess.run(["ffmpeg","-v","error","-ss",f"{mid:.2f}","-i",VID,"-frames:v","1",
        "-vf",f"scale={W}:{H}","-f","rawvideo","-pix_fmt","rgb24","-"],capture_output=True)
    a = np.frombuffer(p.stdout, np.uint8)
    if a.size != W*H*3: return i, None
    a = a.reshape(H, W, 3)[int(H*0.70):, :, :].astype(int)
    r, g, b = a[...,0], a[...,1], a[...,2]
    feats = {
      "white": ((r > 225) & (g > 225) & (b > 225)).sum(),
      "orange": ((r > 220) & (g > 110) & (g < 180) & (b < 70)).sum(),
      "navy": ((b > 90) & (b > r + 50) & (b > g + 30) & (r < 90)).sum(),
      "red": ((r > 190) & (g < 60) & (b < 60)).sum(),
      "yellow": ((r > 220) & (g > 200) & (b < 80)).sum(),
      "purple": ((r > 90) & (b > 140) & (g < 80) & (b > r)).sum(),
    }
    return i, {k: int(v) for k, v in feats.items()}
with ThreadPoolExecutor(6) as ex:
    res = dict(ex.map(grab, range(len(lines))))
out = []
for i, (s, e, t) in enumerate(lines):
    out.append({"i": i, "s": s, "e": e, "text": t, **(res[i] or {})})
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=0)
