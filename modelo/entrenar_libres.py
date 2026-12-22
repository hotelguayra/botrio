"""Ajuste por Paso de los Libres para 5 a 7 días: regresión sobre lo que le queda sin explicar al modelo principal.
Usa la altura del día anterior, que es la que está disponible al predecir. Escribe libres.json y actualiza arranque.json.
Se corre desde modelo/datos_entrenamiento, después de validar_aprendizaje.py: python ../entrenar_libres.py"""
exec(open('../entrenar.py',encoding='utf8').read().split("model={}")[0])
o=daily(rd('h72.json'))[1];V=o.copy()
for i in range(N):
  if np.isnan(o[i]):
    for k in (1,2,3):
      if i>=k and not np.isnan(o[i-k]):V[i]=o[i-k];break
arr=json.load(open('../arranque.json',encoding='utf8'));sal={}
for name,T,L,al in (('ciudad',Cm,Cl,3.5),('boca',Bm,Bl,2.9)):
  for h in (5,6,7):
    I=[];X=[];Y=[]
    for i in range(12,N-h):
      if np.isnan(T[i+h]):continue
      f=feats(i,h)
      if np.isnan(f).any():continue
      I.append(i);X.append(f);Y.append(T[i+h]-L[i])
    I=np.array(I);X=np.array(X);Y=np.array(Y);lv=Y+L[I];w=1+4*np.clip(lv-(al-1.2),0,1.5);bl=(yr[I]-2000)//3
    G=np.c_[V[I-1],V[I-1]-V[I-2],V[I-1]-V[I-4]];ok=~np.isnan(G).any(1)
    P0=np.zeros(len(Y));P=None
    for k in set(bl):te=bl==k;P0[te]=pr(ridge(X[~te],Y[~te],w[~te]),X[te])
    P=P0.copy()
    for k in set(bl):
      te=(bl==k)&ok;tr=(bl!=k)&ok
      if te.any():P[te]+=pr(ridge(G[tr],(Y-P0)[tr],w[tr]),G[te])
    M=ridge(G[ok],(Y-P0)[ok],w[ok]);hi=ok&(lv>=al-.3)
    print(name,h,f'todos {np.abs(Y-P0)[ok].mean():.3f}->{np.abs(Y-P)[ok].mean():.3f} altos {np.abs(Y-P0)[hi].mean():.3f}->{np.abs(Y-P)[hi].mean():.3f}')
    sal[f'{name}_{h}']={'media':M[0].tolist(),'desvio':M[1].tolist(),'coef':M[2].tolist(),'ord':float(M[3]),'min':G[ok].min(0).tolist(),'max':G[ok].max(0).tolist()}
    d=[(D0+timedelta(int(a)+h)).isoformat() for a in I]
    arr[name][str(h)]=[[x,round(float(e),3)] for x,e in zip(d,Y-P) if x>=(D0+timedelta(N-90)).isoformat()]
json.dump(sal,open('../libres.json','w'));json.dump(arr,open('../arranque.json','w'))
