import json, sys, numpy as np
SR = 2000
def dec(x): n=len(x)//4*4; return x[:n].reshape(-1,4).mean(1)
raw = np.fromfile(sys.argv[1], np.int16).reshape(-1, 2).astype(np.float64)
fin = dec(np.fromfile(sys.argv[2], np.int16).astype(np.float64))
lines = json.load(open(sys.argv[3]))
mono = dec((raw[:,0]+raw[:,1])/2)
N = len(mono); nfft = 1 << (N+20000).bit_length()
MF = np.fft.rfft(mono, nfft)
cs2 = np.concatenate([[0], np.cumsum(mono**2)])
out = []
for x in lines:
    mid = (x["s"]+x["e"])/2; half = max(1.5, (x["e"]-x["s"])/2)
    a = int((mid-half)*SR); b = int((mid+half)*SR); a=max(a,0); b=min(b,len(fin))
    w = fin[a:b] - fin[a:b].mean(); m = len(w)
    num = np.fft.irfft(MF*np.conj(np.fft.rfft(w, nfft)), nfft)[:N-m]
    en = np.sqrt(np.maximum(cs2[m:N]-cs2[:N-m], 1e-9))
    c = num/(en*np.sqrt((w**2).sum())+1e-9)
    k = int(np.argmax(np.abs(c))); off = (k - a)/SR
    rs, re_ = int((x["s"]+off)*8000), int((x["e"]+off)*8000)
    seg = raw[max(rs,0):max(re_,1)]
    rec = {**{kk:x[kk] for kk in ("i","s","e","text","style")}, "offset": round(off,2), "corr": round(float(abs(c[k])),3)}
    if len(seg) >= 800:
        fl = seg[:len(seg)//400*400].reshape(-1,400,2)
        el = 10*np.log10((fl[...,0]**2).mean(1)+1); er = 10*np.log10((fl[...,1]**2).mean(1)+1)
        mx = np.maximum(el, er); loud = mx > np.percentile(mx, 50)
        d = (el-er)[loud]
        rec.update(lr_db_median=round(float(np.median(d)),1), frac_L=round(float((d>3).mean()),2), frac_R=round(float((d<-3).mean()),2))
    out.append(rec)
json.dump(out, open(sys.argv[4],"w"), ensure_ascii=False, indent=0)
