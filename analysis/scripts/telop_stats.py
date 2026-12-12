import re, sys, statistics as st, unicodedata
from collections import Counter
path = sys.argv[1]
rx = re.compile(r'^\[(\d+):(\d+\.\d+) - (\d+):(\d+\.\d+)\] (.*)$')
rows=[]
for i,l in enumerate(open(path,encoding='utf-8-sig').read().splitlines(),1):
    m=rx.match(l)
    if not m: print("NOPARSE",i,repr(l)); continue
    s=int(m[1])*60+float(m[2]); e=int(m[3])*60+float(m[4]); t=m[5]
    rows.append(dict(n=i,s=s,e=e,d=e-s,t=t))
def width(x):  # 全角=1, 半角=0.5
    return sum(1 if unicodedata.east_asian_width(c) in 'FWA' else 0.5 for c in x)
# classify
texts=[r['t'] for r in rows]
for k,r in enumerate(rows):
    t=r['t']
    if r['d']>20: r['kind']='header'
    elif r['s']<15: r['kind']='highlight'
    elif re.match(r'^[①-⑳]',t): r['kind']='numbered'
    elif k+1<len(rows) and rows[k+1]['d']>20 and rows[k+1]['t'].split(' / ')[-1]==t: r['kind']='door'
    elif t in ('おまけ',): r['kind']='door'
    else: r['kind']='dialogue'
print("kinds",Counter(r['kind'] for r in rows))
for r in rows:
    if r['kind']!='dialogue': print(f"  {r['kind']:9} {r['s']:7.2f}-{r['e']:7.2f} ({r['d']:6.2f}s) {r['t']}")
dl=[r for r in rows if r['kind']=='dialogue']
segs=[ [p for p in re.split(r' {1,}',r['t']) if p] for r in dl]
nlines=Counter(len(s) for s in segs)
print("\n台詞テロップ数",len(dl),"行数分布(スペース区切り=改行)",dict(nlines))
lw=[width(p) for s in segs for p in s]
tw=[width(r['t'].replace(' ','')) for r in dl]
def q(a,p): a=sorted(a); return a[min(len(a)-1,int(len(a)*p))]
print("1行(表示行)の全角換算文字数: min",min(lw),"p50",q(lw,.5),"p90",q(lw,.9),"p95",q(lw,.95),"max",max(lw))
one=[width(s[0]) for s in segs if len(s)==1]; two=[sum(width(p) for p in s) for s in segs if len(s)==2]
print("1行テロップ総文字: p50",q(one,.5),"p90",q(one,.9),"max",max(one))
print("2行テロップ総文字: min",min(two),"p50",q(two,.5),"p90",q(two,.9),"max",max(two))
print("2行テロップ: 1行目/2行目文字数の例",[ (width(s[0]),width(s[1])) for s in segs if len(s)==2][:25])
d=[r['d'] for r in dl]
print("表示時間(秒): min",round(min(d),2),"p10",round(q(d,.1),2),"p50",round(q(d,.5),2),"p90",round(q(d,.9),2),"max",round(max(d),2))
cps=[width(r['t'].replace(' ',''))/r['d'] for r in dl if r['d']>0]
print("文字/秒: p10",round(q(cps,.1),1),"p50",round(q(cps,.5),1),"p90",round(q(cps,.9),1),"max",round(max(cps),1))
gaps=[dl[i+1]['s']-dl[i]['e'] for i in range(len(dl)-1)]
print("隣接テロップの隙間: 0秒の割合",round(sum(1 for g in gaps if abs(g)<0.005)/len(gaps),3),"重なり",sum(1 for g in gaps if g<-0.005),"隙間>0.5s",[(round(dl[i]['e'],2),round(g,2)) for i,g in enumerate(gaps) if g>0.5])
# 端数: タイムコードがフレーム(29.97)に乗っているか
fr=30000/1001
off=[abs(r['s']*fr-round(r['s']*fr)) for r in rows]
print("開始時刻がフレーム境界から0.1フレーム以内の割合",round(sum(1 for o in off if o<0.1)/len(off),3))
# 記号
allt=''.join(texts)
print("記号の出現:",{c:allt.count(c) for c in '？?！!、。・「」『』（）()◯〇○%％,，～〜…ー/' if allt.count(c)})
print("句読点を含む行",[r['t'] for r in rows if re.search('[、。]',r['t'])])
print("全角スペース",allt.count('　'),"連続半角スペース",[r['t'] for r in rows if '  ' in r['t']])
print("数字表記",sorted(set(re.findall(r'[0-9０-９][0-9０-９,，.]*[万億兆円%年月日歳人戸棟]*',allt))))
print("漢数字",sorted(set(re.findall(r'[一二三四五六七八九十百千]+[つ人回年]',allt))))
