import json,sys,re,math
import numpy as np
from collections import defaultdict
from datetime import date,timedelta
sys.stdout.reconfigure(encoding='utf8')
J=lambda f:json.load(open(f,encoding='utf8'))
D0=date(2000,1,1);N=(date(2026,12,12)-D0).days+1
ix=lambda s:(date.fromisoformat(s[:10])-D0).days
from datetime import datetime
def rd(f):
  out=[]
  for x in J(f):
    v=x['valor']
    if v is None or not -1<v<20: continue
    t=datetime.fromisoformat(x['timestart'].replace('Z',''))-timedelta(hours=3)
    out.append((t,float(v)))
  return out
def pna(f):
  s=re.sub(r'\s+',' ',re.sub('<[^>]*>',' ',open(f,encoding='utf8').read()))
  return [(datetime.fromisoformat(a+' '+b),float(c)) for a,b,c in re.findall(r'(\d{4}-\d\d-\d\d) (\d\d:\d\d) ([\d.]+) Mts',s)]
def daily(o):
  mx=np.full(N,np.nan);last=np.full(N,np.nan);lt={}
  for t,v in o:
    i=(t.date()-D0).days
    if 0<=i<N:
      if not mx[i]>=v:mx[i]=v
      if i not in lt or t>=lt[i]:lt[i]=t;last[i]=v
  return mx,last
g=rd('h83.json');p=pna('pna740y.html');print('PNA ciudad',len(p),p[-1],p[0])
Cm,Cl=daily(g+p);Bm,Bl=daily(rd('h84.json'));_,Kl=daily(rd('h79.json'));_,Ul=daily(rd('h81.json'))
q=J('flh.json')['daily'];Q=np.full(N,np.nan)
for t,v in zip(q['time'],q['river_discharge']):
  if v is not None and ix(t)<N:Q[ix(t)]=v
R=np.zeros(N)
for k in '1234':
  d=J(f'p{k}.json')['daily'];R+=np.array([x or 0 for x in d['precipitation_sum']][:N])/4
def wind(f):
  h=J(f)['hourly'];n=N*24
  s=np.array([x if x is not None else 0 for x in h['wind_speed_10m']][:n],float);a=np.radians(np.array([x if x is not None else 0 for x in h['wind_direction_10m']][:n],float))
  # componente desde el SE, con signo y cuadratica (tension de arrastre)
  c=s*np.cos(a-math.radians(135));e=s*np.cos(a-math.radians(180))
  return (c*np.abs(c)/100).reshape(-1,24).mean(1),(e*np.abs(e)/100).reshape(-1,24).mean(1)
WP,SP=wind('w_plata.json');WB,SB=wind('w_boca.json')
lq=np.log1p(Q)
def at(a,i):return a[i] if 0<=i<N else np.nan
def feats(i,h):
  t=i+h
  c,b,k,u=Cl[i],Bl[i],Kl[i],Ul[i]
  r=lambda a,z:float(R[max(0,a):z+1].sum())
  return [c,b,c-at(Cl,i-1),b-at(Bl,i-1),b-at(Bl,i-3),k,k-at(Kl,i-1),k-at(Kl,i-3),u,u-at(Ul,i-1),u-at(Ul,i-3),
   at(lq,t),at(lq,t-1),at(lq,t-2),at(lq,i),at(Q,t)/500,at(Q,t-2)/500,(at(Q,t)/500)*max(0,b-1.5),
   r(t-1,t)/50,r(t-4,t-2)/50,r(i-6,i)/50,
   at(WP,t),at(WP,t-1),at(SP,t),at(WB,t),at(WP,i),at(SP,i)]
def ridge(X,y,w,l=3.):
  m=X.mean(0);s=X.std(0)+1e-9;Z=(X-m)/s;yb=np.average(y,weights=w)
  A=(Z*w[:,None]).T@Z+l*np.eye(Z.shape[1]);mz=np.average(Z,axis=0,weights=w)
  b=np.linalg.solve((Z*w[:,None]).T@(Z-mz)+l*np.eye(Z.shape[1]),(Z*w[:,None]).T@(y-yb))
  return m,s,b,yb-mz@b
pr=lambda M,X:((X-M[0])/M[1])@M[2]+M[3]
yr=np.array([(D0+timedelta(i)).year for i in range(N)])
model={}
for name,T,L,al in (('ciudad',Cm,Cl,3.5),('boca',Bm,Bl,2.9)):
  for h in range(1,8):
    I=[];X=[];Y=[]
    for i in range(8,N-h):
      if np.isnan(T[i+h]):continue
      f=feats(i,h)
      if np.isnan(f).any():continue
      I.append(i);X.append(f);Y.append(T[i+h]-L[i])
    I=np.array(I);X=np.array(X);Y=np.array(Y);lv=Y+L[I]
    w=1+4*np.clip(lv-(al-1.2),0,1.5)
    P=np.zeros(len(Y))
    blocks=(yr[I]-2000)//3
    for b in set(blocks):
      te=blocks==b;P[te]=pr(ridge(X[~te],Y[~te],w[~te]),X[te])
    P+=L[I];per=L[I];e=lv-P
    ae=lambda z,m=slice(None):np.abs(z[m]).mean()
    hi=lv>=al-.3;up=(L[I]<al)&(lv>=al)
    nr=yr[I]>=2025
    al_p=P>=al-.2
    print(f"{name} h{h} n={len(Y)} MAE {ae(e):.2f} vs pers {ae(lv-per):.2f} | altos n={hi.sum()} MAE {ae(e,hi):.2f} vs {ae((lv-per),hi):.2f} sesgo {e[hi].mean():+.2f} | cruces n={up.sum()} detect {100*al_p[up].mean():.0f}% falsas {100*(lv[al_p]<al-.2).mean():.0f}% | 2025+ n={nr.sum()} {ae(e,nr) if nr.any() else float('nan'):.2f} vs {ae(lv-per,nr) if nr.any() else float('nan'):.2f}")
    M=ridge(X,Y,w)
    # errores en funcion del nivel previsto
    bins={}
    for nm,m in (('bajo',P<al-1),('medio',(P>=al-1)&(P<al-.4)),('alto',P>=al-.4)):
      bins[nm]={'n':int(m.sum()),'q':[round(float(v),3) for v in np.quantile(e[m],[.05,.1,.25,.5,.75,.9,.95])]}
    model[f'{name}_{h}']={'media':M[0].tolist(),'desvio':M[1].tolist(),'coef':M[2].tolist(),'ord':float(M[3]),'err':bins,'mae':round(float(ae(e)),3),'mae_pers':round(float(ae(lv-per)),3),'n':len(Y),'min':X.min(0).tolist(),'max':X.max(0).tolist()}
    if h in(2,4):print('   err',bins)
json.dump(model,open('modelo.json','w'))
