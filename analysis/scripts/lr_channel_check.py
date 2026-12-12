import sys, numpy as np
x = np.frombuffer(sys.stdin.buffer.read(), np.int16).reshape(-1,2).astype(float)
L, R = x[:,0], x[:,1]
c = np.corrcoef(L, R)[0,1]
f = x[:len(x)//400*400].reshape(-1,400,2)
el = 10*np.log10((f[...,0]**2).mean(1)+1); er = 10*np.log10((f[...,1]**2).mean(1)+1)
mx = np.maximum(el, er); loud = mx > np.percentile(mx, 40)
d = (el-er)[loud]
print(f"corr={c:.3f} L優位={(d>3).mean():.0%} R優位={(d<-3).mean():.0%} 中間={(abs(d)<=3).mean():.0%}")
