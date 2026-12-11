#!/usr/bin/env python3
"""Research baseline; no odds or goalie feed implied. Standard library only."""
import argparse, datetime as dt, json, math, time, urllib.request, collections
from pathlib import Path
from zoneinfo import ZoneInfo
VERSION='NHL 1.0 research'
API='https://api-web.nhle.com/v1/schedule/'
def fetch(day):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(API+str(day),headers={'User-Agent':'SharpHandicapper/1.0'}),timeout=35) as r: return json.load(r)
        except (OSError,ValueError):
            if attempt==3: raise
            time.sleep(2**attempt)
def collect(start,end):
    rows={}; day=start
    while day<=end:
        week=fetch(day)['gameWeek']; dates=[dt.date.fromisoformat(x['date']) for x in week]
        if day not in dates: raise ValueError(f'Missing schedule date {day}')
        for d in week:
            if not str(start)<=d['date']<=str(end): continue
            for g in d['games']:
                if g['gameType'] not in (2,3): continue
                a,h=g['awayTeam'],g['homeTeam']; final=g['gameState'] in ('OFF','FINAL'); period=g.get('gameOutcome',{}).get('lastPeriodType')
                row=dict(id=str(g['id']),date=d['date'],away=a['abbrev'],home=h['abbrev'],start=g.get('startTimeUTC'),neutral=g.get('neutralSite'),state=g['gameState'],final=final,period=period,type=g['gameType'])
                if final:
                    if period not in ('REG','OT','SO'): raise ValueError('Missing final outcome '+row['id'])
                    x,y=int(a['score']),int(h['score']); row.update(away_score=x,home_score=y,away_reg=x-int(period!='REG' and x>y),home_reg=y-int(period!='REG' and y>x)) if g['gameType']==2 or period=='REG' else row.update(away_score=x,home_score=y,away_reg=None,home_reg=None)
                rows[row['id']]=row
        day=max(dates)+dt.timedelta(days=1); time.sleep(.12)
    return sorted(rows.values(),key=lambda x:(x['date'],x['id']))
def ratings(games, asof, half=None, hca=.25):
    obs=[]
    for g in games:
        if not g['final'] or g.get('away_reg') is None or g['date']>=str(asof): continue
        w=2**(-(asof-dt.date.fromisoformat(g['date'])).days/half) if half else 1
        v=hca/2 if g.get('neutral') is False else 0
        obs.extend([(g['home'],g['away'],g['home_reg']-v,w),(g['away'],g['home'],g['away_reg']+v,w)])
    if not obs:return {}
    base=sum(x*w for _,_,x,w in obs)/sum(w for *_,w in obs); teams=sorted({a for a,*_ in obs}); own=collections.defaultdict(list); against=collections.defaultdict(list)
    for a,b,x,w in obs:own[a].append((b,x,w));against[b].append((a,x,w))
    off={a:0 for a in teams}; de=off.copy()
    def avg(rows,adj):return sum(w*(x-base-adj[b]) for b,x,w in rows)/(3+sum(w for b,x,w in rows))
    rawo={a:avg(own[a],de) for a in teams};rawd={a:avg(against[a],off) for a in teams}
    for _ in range(25):
        no={a:avg(own[a],de) for a in teams}; nd={a:avg(against[a],no) for a in teams};off,de=no,nd
    return {a:dict(n=len(own[a]),off=off[a],defense=de[a],raw_off=rawo[a],raw_def=rawd[a],mean=base,sos=sum(w*(off[b]-de[b]) for b,x,w in own[a])/sum(w for b,x,w in own[a])) for a in teams}
def blend(p,c,k=6):
    out={}
    for t in p.keys()|c.keys():
        if t not in p:out[t]=c[t].copy();continue
        if t not in c:out[t]=p[t].copy();continue
        w=c[t]['n']/(c[t]['n']+k);out[t]={x:w*c[t][x]+(1-w)*p[t][x] for x in ('off','defense','raw_off','raw_def','mean','sos')};out[t]['n']=c[t]['n']
    return out
def probabilities(h,a):
    def pm(l):return [math.exp(-l)*l**i/math.factorial(i) for i in range(31)]
    hp,ap=pm(h),pm(a); win=tie=cover=0
    for i,x in enumerate(hp):
        for j,y in enumerate(ap):
            w=x*y;win+=w*(i>j);tie+=w*(i==j);cover+=w*(i-j>=2)
    return dict(home_win=win+tie*.5,reg_home_win=win,reg_tie=tie,home_minus_1_5=cover,away_plus_1_5=1-cover)
def project(r,h,a,venue=.25,raw=False,rest=0):
    if h not in r or a not in r or h==a:return None
    x,y=r[h],r[a];base=(x['mean']+y['mean'])/2; o,d=('raw_off','raw_def') if raw else ('off','defense')
    hg=max(.25,min(8,base+x[o]+y[d]+(venue+rest)/2));ag=max(.25,min(8,base+y[o]+x[d]-(venue+rest)/2));return dict(home=hg,away=ag,margin=hg-ag,total=hg+ag,**probabilities(hg,ag))
def backtest(prior,current):
    out=collections.defaultdict(list); dates=sorted({g['date'] for g in current if g['final']}); p=ratings(prior,dt.date.fromisoformat(dates[0])) if dates else {}
    for day in dates:
        c=ratings(current,dt.date.fromisoformat(day)); b=blend(p,c); recent=ratings(current,dt.date.fromisoformat(day),30)
        for g in current:
            if g['date']!=day or not g['final'] or g.get('home_reg') is None:continue
            h,a=g['home'],g['away'];v=.25 if g['neutral'] is False else 0
            if min(c.get(h,{}).get('n',0),c.get(a,{}).get('n',0))<5:continue
            preds={k:project(r,h,a,v,raw=k=='raw') for k,r in [('historical',p),('current',c),('recent',recent),('primary',b),('raw',b)]}
            if any(x is None for x in preds.values()):continue
            actual=g['home_score']>g['away_score'];margin=g['home_reg']-g['away_reg'];total=g['home_reg']+g['away_reg']
            for k,z in preds.items():out[k].append((abs(z['margin']-margin),abs(z['total']-total),int((z['home_win']>=.5)==actual),(z['home_win']-actual)**2))
    return {k:dict(n=len(v),margin_mae=sum(x[0] for x in v)/len(v),total_mae=sum(x[1] for x in v)/len(v),winner_accuracy=sum(x[2] for x in v)/len(v),brier=sum(x[3] for x in v)/len(v)) for k,v in out.items() if v}
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',default='docs/nhl-data.json');ap.add_argument('--backtest',action='store_true');a=ap.parse_args();today=dt.datetime.now(ZoneInfo('America/Chicago')).date();year=today.year if today.month>=9 else today.year-1; start=dt.date(year,9,1);prior=collect(dt.date(year-1,9,1),start-dt.timedelta(days=1));cur=collect(start,today+dt.timedelta(days=2));p=ratings(prior,start);c=ratings(cur,today);recent=ratings(cur,today,30);b=blend(p,c)
    if len(p)<30 or len(c)<30 or sum(g['final'] for g in prior)<1000:raise ValueError('Insufficient league coverage; refuse publication')
    slate=[g for g in cur if str(today)<=g['date']<=str(today+dt.timedelta(days=1))];data=dict(version=VERSION,updated=dt.datetime.now(dt.timezone.utc).isoformat(),through=str(today-dt.timedelta(days=1)),prior_games=sum(g['final'] for g in prior),current_games=sum(g['final'] and g['date']<str(today) for g in cur),models=dict(primary=b,historical=p,current=c,recent=recent,raw=b),games=slate,backtest=backtest(prior,[g for g in cur if g['date']<str(today)]) if a.backtest else None);path=Path(a.out);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data,allow_nan=False));print(f"Historical {data['prior_games']}; current {data['current_games']}; scheduled {len(slate)}; teams {len(c)}")
if __name__=='__main__':main()

