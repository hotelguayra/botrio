"""Simula 26 años de aprendizaje diario y guarda los errores de los últimos 90 días en arranque.json, para que el bot
no empiece de cero. Se corre desde modelo/datos_entrenamiento: python ../validar_aprendizaje.py"""
src=open('../entrenar.py',encoding='utf8').read().split("model={}")[0]
exec(src)
def prep(h):
    I=[];X=[];Y=[]
    for i in range(8,N-h):
        if np.isnan(T[i+h]):continue
        f=feats(i,h)
        if np.isnan(f).any():continue
        I.append(i);X.append(f);Y.append(T[i+h]-L[i])
    I=np.array(I);X=np.array(X);Y=np.array(Y);lv=Y+L[I];w=1+4*np.clip(lv-(al-1.2),0,1.5)
    P=np.zeros(len(Y));bl=(yr[I]-2000)//3
    for b in set(bl):
        te=bl==b;P[te]=pr(ridge(X[~te],Y[~te],w[~te]),X[te])
    return I,(X-X.mean(0))/X.std(0),lv,P+L[I]
def ewma(I,e,h,tau,k):
    c=np.zeros(len(e));s=n=0.;j=0;last=I[0]
    for a in range(len(e)):
        d=np.exp(-(I[a]-last)/tau);s*=d;n*=d;last=I[a]
        while j<a and I[j]+h<I[a]+0:       # solo dias ya terminados al emitir
            g=np.exp(-(I[a]-I[j]-h)/tau);s+=g*e[j];n+=g;j+=1
        c[a]=s/(n+k)
    return c
def lv_(z,m):return np.abs(z[m]).mean()
arr={}
for name,T,L,al in (('ciudad',Cm,Cl,3.5),('boca',Bm,Bl,2.9)):
  arr[name]={}
  for h in range(1,8):
      I,Z,lv,P=prep(h);e=lv-P;hi=lv>=al-.3;hp=P>=al-.4;ry=yr[I]>=2015
      cr=(P<al)&(lv>=al); L0=L[I]
      c=ewma(I,e,h,20,15);c2=ewma(I,e,h,60,15)
      V={'base':0*e,'20/15':c,'20/15 asim':np.where(P>=al-1,np.maximum(c,0),c),'60/15':c2,'60/15 asim':np.where(P>=al-1,np.maximum(c2,0),c2)}
      print(f'## {name} h{h}')
      for k,x in V.items():
          z=e-x;q=P+x;gan=np.mean([lv_(z,yr[I]==y)<=lv_(e,yr[I]==y) for y in set(yr[I])])
          print(f'{k:11s} MAE {np.abs(z).mean():.3f} 2015+ {lv_(z,ry):.3f} altos {lv_(z,hi):.3f} sesgo {z[hi].mean():+.2f} prev.altos {lv_(z,hp):.3f} | detecta {100*(q[lv>=al]>=al).mean():.0f}% falsas {100*(lv[q>=al]<al).mean():.0f}% | años {100*gan:.0f}% | max corr {np.abs(x).max():.2f} p99 {np.quantile(np.abs(x),.99):.2f}')
      f=[(D0+timedelta(int(a)+h)).isoformat() for a in I]
      arr[name][h]=[[d,round(float(x),3)] for d,x in zip(f,e) if d>=(D0+timedelta(N-90)).isoformat()]
json.dump(arr,open('../arranque.json','w'))
