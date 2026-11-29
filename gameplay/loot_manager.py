"""Require repeated observations; bound click retries for each visible drop."""


class LootManager:
    def __init__(self):
        self.tracks=[]
        self.last_scan=None

    def observe(self, hits, stamp):
        if stamp == self.last_scan: return
        self.last_scan=stamp
        tracks=[]; used=set()
        for hit in hits:
            matches=[(i,t) for i,t in enumerate(self.tracks) if i not in used
                     and t['item']['kind']==hit['kind'] and stamp-t['seen']<4
                     and (t['item']['x']-hit['x'])**2+(t['item']['y']-hit['y'])**2<65**2]
            if matches:
                i,track=min(matches,key=lambda it:(it[1]['item']['x']-hit['x'])**2+(it[1]['item']['y']-hit['y'])**2)
                used.add(i)
                track['hits']+=1
            else:
                track=dict(hits=1,attempts=0,clicked=-100)
            track.update(item=hit,seen=stamp)
            tracks.append(track)
        # Keep recent unmatched tracks through brief occlusion without clicking them.
        tracks.extend(t for i,t in enumerate(self.tracks) if i not in used and stamp-t['seen']<4)
        self.tracks=tracks

    def next(self, now):
        for t in self.tracks:
            if t['seen']!=self.last_scan or now-t['seen']>2.5 or t['hits']<2: continue
            if now-t['clicked']<2: continue
            if t['attempts']>=3:
                raise RuntimeError(f"Bonus pickup unconfirmed after 3 attempts: {t['item']['kind']}")
            return t['item']
        return None

    def attempted(self,item,now):
        for t in self.tracks:
            if t['item'] is item:
                t['attempts']+=1; t['clicked']=now
                return

    def clear(self):
        self.tracks=[]; self.last_scan=None
