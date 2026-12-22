"""Modelo de la ciudad a 4-7 días con la altura medida del Gualeguaychú aguas arriba (Ruta 39 y Ruta 130, INA): las
mismas variables de entrenar.py más las de los medidores. Si falta alguno, el bot usa el modelo de siempre.
A 1-3 días y en la Boca se probó y no hubo mejora clara. Escribe medidores.json y actualiza arranque.json.
Se corre desde modelo/datos_entrenamiento, después de entrenar_libres.py: python ../entrenar_medidores.py [días]
Con días (p. ej. 45) solo prueba, sin escribir."""
exec(open('../entrenar.py',encoding='utf8').read().split("model={}")[0])
def tapar(o,n):
  V=o.copy()
  for i in range(N):
    if np.isnan(o[i]):
      for k in range(1,n+1):
        if i>=k and not np.isnan(o[i-k]):V[i]=o[i-k];break
  return V
def serie(d):
  a=np.full(N,np.nan)
  for t,v in d.items():
    if 0<=ix(t)<N:a[ix(t)]=v
  return a
md=J('medidores.json');A=tapar(serie(md['rp39']),2);B=tapar(serie(md['rn130']),2);V=tapar(daily(rd('h72.json'))[1],3)
def grupo(a,b,boca):
  """Mismo orden que medidores() en bot.py: a y b son la altura de hoy, de ayer y de hace 3 días."""
  c=max(0,a[0]-4)
  return [a[0],a[0]-a[1],a[0]-a[2],c,c*max(0,boca-1.5),max(b[0],.5),b[0]-b[1],b[0]-b[2],max(0,b[0]-2)]
T,L,al=Cm,Cl,3.5;sal={};arr=json.load(open('../arranque.json',encoding='utf8'))
for h in map(int,sys.argv[1] if len(sys.argv)>1 else '4567'):
  I=[];X=[]
  for i in range(12,N-h):
    if np.isnan(T[i+h]):continue
    f=feats(i,h)
    if not np.isnan(f).any():I.append(i);X.append(f)
  I=np.array(I);X=np.array(X);lv=T[I+h];Y=lv-L[I];w=1+4*np.clip(lv-(al-1.2),0,1.5);bl=(yr[I]-2000)//3
  G=np.array([grupo((A[i],A[i-1],A[i-3]),(B[i],B[i-1],B[i-3]),Bl[i]) for i in I]);ok=~np.isnan(G).any(1)
  U=np.c_[V[I-1],V[I-1]-V[I-2],V[I-1]-V[I-4]];ul=ok&~np.isnan(U).any(1);Z=np.c_[X,G]
  def cruzada(Z):
    """Predicción de cada bloque de 3 años con un modelo que no lo vio, más el ajuste por Libres (5 a 7 días)."""
    P=np.zeros(len(Y))
    for k in set(bl):
      te=(bl==k)&ok;tr=(bl!=k)&ok
      if te.any():P[te]=pr(ridge(Z[tr],Y[tr],w[tr]),Z[te])
    R_=P.copy()
    if h>=5:
      for k in set(bl):
        te=(bl==k)&ul;tr=(bl!=k)&ul
        if te.any():R_[te]+=pr(ridge(U[tr],(Y-P)[tr],w[tr]),U[te])
    return P,R_
  _,P1=cruzada(X);Pz,P=cruzada(Z)
  hi=ok&(lv>=al-.3);up=ok&(L[I]<al)&(lv>=al)
  def nota(p):
    e=Y-p;q=ok&(p+L[I]>=al-.2);return f"todos {np.abs(e[ok]).mean():.3f} altos {np.abs(e[hi]).mean():.3f} sesgo {e[hi].mean():+.2f} detecta {100*(p+L[I]>=al-.2)[up].mean():.0f}% falsas {100*(lv[q]<al-.2).mean():.0f}%"
  mej=[np.abs((Y-P1)[hi&(bl==k)]).mean()-np.abs((Y-P)[hi&(bl==k)]).mean() for k in sorted(set(bl)) if (hi&(bl==k)).any()]
  print(f'ciudad {h} d, {hi.sum()} días altos: {nota(P1)}  ->  {nota(P)} | mejora por bloque',' '.join(f'{x:+.2f}' for x in mej),flush=True)
  M=ridge(Z[ok],Y[ok],w[ok]);n=lambda m,g:{'media':m[0].tolist(),'desvio':m[1].tolist(),'coef':m[2].tolist(),'ord':float(m[3]),'min':g.min(0).tolist(),'max':g.max(0).tolist()}
  e=(Y-P)[ok];pv=(P+L[I])[ok]
  q={x:{'n':int(m.sum()),'q':[round(float(v),3) for v in np.quantile(e[m],[.05,.1,.25,.5,.75,.9,.95])]} for x,m in (('bajo',pv<al-1),('medio',(pv>=al-1)&(pv<al-.4)),('alto',pv>=al-.4))}
  sal[f'ciudad_{h}']={**n(M,Z[ok]),'err':q,'mae':round(float(np.abs(e).mean()),3),'n':int(ok.sum())}
  if h>=5:sal[f'ciudad_{h}']['libres']=n(ridge(U[ul],(Y-Pz)[ul],w[ul]),U[ul])
  d=[(D0+timedelta(int(a)+h)).isoformat() for a in I[ok]]
  arr['ciudad'][str(h)]=[[x,round(float(v),3)] for x,v in zip(d,e) if x>=(D0+timedelta(N-90)).isoformat()]
if len(sys.argv)<2:
  sal['escala']={k:[round(float(x),2) for x in np.nanpercentile(z,[75,90,97,99])] for k,z in (('rp39',A),('rn130',B))}
  json.dump(sal,open('../medidores.json','w'));json.dump(arr,open('../arranque.json','w'))
