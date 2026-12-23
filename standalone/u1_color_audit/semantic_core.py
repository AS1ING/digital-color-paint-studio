# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure semantic ontology and multi-view fusion; no Blender or AI dependencies."""
import numpy as np
import colorsys

# Group, Russian, English search prompt; most specific prompts take precedence.
CATALOG=[
 ('Фигура','Лицо','human face',2),('Фигура','Волосы','hair',2),('Фигура','Руки','hand',2),
 ('Фигура','Руки и предплечья','arm',2),('Фигура','Одежда','clothing',2),('Фигура','Обувь','shoe',2),
 ('Фигура','Головной убор','hat',2),('Надписи','Буквы','lettering',1),('Надписи','Цифры','numerals',3),
 ('Предметы','Книга','book',1),('Предметы','Свиток','scroll',2),('Предметы','Сундук','chest',1),
 ('Предметы','Рамка','picture frame',2),('Предметы','Портрет','portrait',2),
 ('Предметы','Архитектура','building',1),('Предметы','Животное','animal',1),
 ('Предметы','Птица','bird',2),('Предметы','Растение','plant',2),('Предметы','Инструмент','tool',2),
 ('Фигура','Фигура человека','person',1),('Основание','Основание','base plate',1),
 ('Фигура','Глаза','eye',3),('Фигура','Губы','lips',3),('Фигура','Пуговицы','button',3),
 ('Фигура','Украшение','jewelry',3)]
GROUP_EN={'Фигура':'Figure','Надписи':'Text','Предметы':'Objects','Основание':'Base'}
def catalog(level,custom=''):
 n={'OBJECTS':1,'DETAILS':2,'MICRO':3}[level]
 rows=[r[:3] for r in CATALOG if r[3]<=n]
 # Specific categories first; person/base are fallback, fine details override.
 extra=[('Предметы',s.strip(),s.strip()) for s in custom.split(',') if s.strip()]
 fine=[r[:3] for r in CATALOG if r[3]==3 and n==3]
 return (extra+fine+[r for r in rows if r not in fine])[:32]

def color(sid):
 if sid<0:return (.19,.19,.19,1.)
 h=(.618033988749895*sid+.13)%1
 return (*colorsys.hsv_to_rgb(h,.64,.90),1.)

def fuse(scores,seen,a,b,norm,area,threshold=.45):
 """One winning semantic class per face. Preserve observed negatives and
 propagate only into unseen/undersampled adjacent faces, never across shells."""
 score=np.asarray(scores,np.float32);seen=np.asarray(seen,np.float32)
 n=len(seen)
 if score.ndim!=2 or score.shape[1]!=n or not np.isfinite(score).all() or not np.isfinite(seen).all() or np.any((score<0)|(score>1.00001)) or np.any(seen<0):
  raise ValueError('Invalid semantic scores')
 lab=np.full(n,-1,np.int32)
 # Prompt priority: specific masks claim only confident faces; broad masks fill remainder.
 for k,row in enumerate(score):
  take=(lab<0)&(row>=threshold)&(seen>0)&(area>0)
  lab[take]=k
 # For masks with very low pixel support, trust neighbors only where a clear majority
 # agrees. Keep explicit visible negatives; face depth/normal separation is retained.
 cos=np.einsum('ij,ij->i',norm[a],norm[b]);w=np.clip((cos+.10)/1.1,.01,1.)**2
 for _ in range(7):
  unknown=(lab<0)&(seen==0)&(area>0)
  if not unknown.any():break
  src=np.r_[a,b];dst=np.r_[b,a];ww=np.r_[w,w]
  valid=unknown[dst]&(lab[src]>=0)&(ww>.07)
  ss=src[valid];dd=dst[valid];weights=ww[valid]
  if not len(dd):break
  keys=dd.astype(np.int64)*score.shape[0]+lab[ss]
  order=np.argsort(keys);keys=keys[order];weights=weights[order]
  st=np.r_[0,np.flatnonzero(keys[1:]!=keys[:-1])+1]
  kk=keys[st];tot=np.add.reduceat(weights,st);face=kk//score.shape[0]
  sums=np.bincount(face,weights=tot,minlength=n)
  # unique winning category with >= 75% of adjacent support
  ok=(tot>=.75*sums[face])&(tot>.12)
  if not ok.any():break
  lab[face[ok]]=kk[ok]%score.shape[0]
 return lab

def complete_shapes(classes,shapes,area):
 """Only coherent concavity-bounded parts can fill unobserved sidewalls.
 Keep existing class assignments and do not infer a class for a mixed shape."""
 out=np.asarray(classes,np.int32).copy();shape=np.asarray(shapes)
 valid=(shape>=0)&(area>0)
 if not np.any(valid & (out>=0)):return out
 _,ix=np.unique(shape[valid],return_inverse=True);labs=out[valid];a=area[valid]
 totals=np.bincount(ix,weights=a)
 k=int(labs.max())+1
 if len(totals)*k>12_000_000:return out
 known=labs>=0
 votes=np.bincount(ix[known]*k+labs[known],weights=a[known],minlength=len(totals)*k).reshape(-1,k)
 # Bound memory for very large shape counts: use sparse aggregation in caller if needed.
 winner=votes.argmax(1);best=votes[np.arange(len(votes)),winner];observed=votes.sum(1)
 trust=(best>=.78*totals)&(best>=.96*observed)&(best>0.)
 result=labs.copy();fill=(labs<0)&trust[ix];result[fill]=winner[ix[fill]]
 out[valid]=result
 return out
