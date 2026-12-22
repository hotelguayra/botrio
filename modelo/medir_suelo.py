"""Humedad del suelo y tiempos entre puertos: escribe suelo.json. Se corre desde modelo/datos_entrenamiento,
después de entrenar.py: python ../medir_suelo.py

Con suelo mojado y lluvia fuerte la predicción de la ciudad falla más. Acá se mide cuánto hay que ampliar el rango
(percentiles 10 y 90 del error) para que acierte el 80%, siempre probando en años que no se usaron para calcularlo.
Corregir la altura con la humedad se probó y se descartó: con río alto empeoraba."""
import sys
sys.path.insert(0,'..')
exec(open('../entrenar.py',encoding='utf8').read().split("model={}")[0])
import tiempos
LLUVIA=40;d=J('suelo.json')
A=np.array([[np.nan if v is None else v for v in x['v']][:N] for x in d],float)
zonas={'propia':A[:4].mean(0),'uruguay':A[4:].mean(0)};S=zonas['propia'];umbral=float(np.percentile(S,67))
T,L,al=Cm,Cl,3.5;factores={}
def factor(e,lo,hi):
  for f in np.arange(1,3.01,.05):
    if ((e>=f*lo)&(e<=f*hi)).mean()>=.8:return float(f)
  return 3.
for h in range(1,8):
  I=[];X=[]
  for i in range(8,N-h):
    if np.isnan(T[i+h]):continue
    f=feats(i,h)
    if not np.isnan(f).any():I.append(i);X.append(f)
  I=np.array(I);X=np.array(X);lv=T[I+h];Y=lv-L[I];w=1+4*np.clip(lv-(al-1.2),0,1.5);bl=(yr[I]-2000)//3;P=np.zeros(len(Y))
  for b in set(bl):te=bl==b;P[te]=pr(ridge(X[~te],Y[~te],w[~te]),X[te])
  P+=L[I];e=lv-P;k=np.where(P<al-1,0,np.where(P<al-.4,1,2));g=(S[I]>=umbral)&(np.array([R[i+1:i+h+1].sum() for i in I])>=LLUVIA)
  q=lambda m,p:np.array([np.quantile(e[m&(k==c)],p) for c in range(3)])[k]
  lo=np.zeros(len(e));hi=lo.copy();F=np.ones(len(e))
  for b in set(bl):
    te=bl==b;a,z=q(~te,.1),q(~te,.9);lo[te]=a[te];hi[te]=z[te];m=~te&g;F[te&g]=factor(e[m],a[m],z[m])
  def nota(f):
    a,z=(f*lo)[g],(f*hi)[g];x=e[g];return ((x>=a)&(x<=z)).mean(),((z-a)+10*np.clip(a-x,0,None)+10*np.clip(x-z,0,None)).mean()
  (c0,p0),(c1,p1)=nota(np.ones(len(e))),nota(F);usa=p1<p0 and abs(c1-.8)<abs(c0-.8)
  f=factor(e[g],q(k>=0,.1)[g],q(k>=0,.9)[g])
  print(f"ciudad {h} d: {g.sum()} días, dentro del rango {100*c0:.0f}% -> {100*c1:.0f}%, puntaje {p0:.2f} -> {p1:.2f} (menos es mejor), factor {f:.2f} {'SE USA' if usa else 'no se usa'}")
  if usa:factores[str(h)]=round(f,2)
s={}
for k,a in (('libres','h72'),('concordia','h79'),('concepcion','h81'),('boca','h84')):
  l=daily(rd(a+'.json'))[1];s[k]={(D0+timedelta(i)).isoformat():float(l[i]) for i in range(N) if not np.isnan(l[i])}
s.update(J('medidores.json'));s['ciudad']={(D0+timedelta(i)).isoformat():float(Cl[i]) for i in range(N) if not np.isnan(Cl[i])}
tr=tiempos.traslados(s);tt=[]
for a,b,_ in tiempos.TRAMOS:
  r=[(v,n) for x,y,f,v,n in tr if (x,y)==(a,b)];c=float(np.median([v for v,_ in r]));o={'desde':a,'hasta':b,'corte':round(c,1)}
  for nm,z in (('bajas',[n for v,n in r if v<c]),('altas',[n for v,n in r if v>=c])):o[nm]={'n':len(z),'q':[int(round(x)) for x in np.percentile(z,[25,50,75])]}
  tt.append(o);print(o)
json.dump({'umbral_mojado':round(umbral,4),'lluvia_mm':LLUVIA,'factor_ciudad':factores,
 'percentiles':{k:[round(float(x),4) for x in np.percentile(z,range(0,101,5))] for k,z in zonas.items()},'tiempos':tt},open('../suelo.json','w'))
