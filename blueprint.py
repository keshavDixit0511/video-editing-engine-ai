"""Frame-level style measurements. No source pixels or speech stored in templates."""
import json
import math
from pathlib import Path
import subprocess
import cv2
import numpy as np

from short_sound import accents, sample
from short_timeline import FPS
from studio_update import atomic

VERSION = 4
LIMIT = 180


def lettering(frame):
    """Estimate oversized flat ink regions, including connected Indic headlines."""
    h,w = frame.shape[:2]
    hsv = cv2.cvtColor(frame,cv2.COLOR_BGR2HSV)
    best, result = 0, None
    for mask in (cv2.inRange(hsv,(0,142,65),(179,255,255)),
                 cv2.inRange(hsv,(0,0,214),(179,45,255))):
        count,labels,stats,_ = cv2.connectedComponentsWithStats(mask)
        # Reject tiny texture components before entering Python.
        for i in np.flatnonzero(stats[:,4]>.003*h*w):
            if i==0:
                continue
            x,y,b,d,n = map(int,stats[i])
            if not (.08*h <= d <= .76*h and b>.055*w and .13<n/(b*d)<.86
                    and n>.003*h*w and .08*h<y+d/2<.84*h):
                continue
            roi = frame[y:y+d,x:x+b][labels[y:y+d,x:x+b]==i]
            avg,dev = cv2.meanStdDev(roi.reshape(-1,1,3))
            if dev.max()>32:
                continue
            score = n/(10+dev.max())
            if score>best:
                best = score
                result = dict(x=round((x+b/2)/w,3),y=round((y+d/2)/h,3),
                              height=round(d/h,3),rgb=np.rint(avg[::-1,0]).astype(int).tolist())
    return result


def displacement(old,gray):
    # Phase correlation rejects weak peaks. Normalize movement across aspect ratios.
    h,w = gray.shape
    (x,y),confidence = cv2.phaseCorrelate(old.astype('f'),gray.astype('f'))
    if confidence<.18 or abs(x)>w*.24 or abs(y)>h*.24:
        return 0.,0.
    return round(x/w,4),round(y/h,4)


def scan(path):
    cap = cv2.VideoCapture(str(path))
    rows = []
    if not cap.isOpened():
        raise ValueError("Unable to open video")
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not 0<fps<1000:
            raise ValueError("Missing video frame rate")
        old = None
        while True:
            ok,frame = cap.read()
            if not ok:
                break
            pts = cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            if not rows:
                origin = pts
            t = pts-origin
            if rows and not t>rows[-1]['t']:
                t = rows[-1]['t']+1/fps
            if t>=LIMIT:
                break
            h,w = frame.shape[:2]
            scale = 256/max(h,w)
            small = cv2.resize(frame,(max(2,round(w*scale)),max(2,round(h*scale))),interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
            if old is None or old.shape!=gray.shape:
                old = gray
            delta = cv2.norm(old,gray,cv2.NORM_L1)/gray.size
            dx,dy = displacement(old,gray)
            rows.append(dict(t=round(t,6),delta=round(delta,2),dx=dx,dy=dy,
                             light=round(gray.mean(),1),contrast=round(gray.std(),1),
                             ink=lettering(small)))
            old = gray
    finally:
        cap.release()
    if len(rows)<2:
        raise ValueError("Reference could not be decoded")
    duration = min(LIMIT,rows[-1]['t']+1/fps)
    try:
        audio = subprocess.check_output(["ffprobe","-v","error","-select_streams","a:0",
                                         "-show_entries","stream=index","-of","csv=p=0",str(path)])
        beats = accents(sample(path,duration,8000)) if audio.strip() else []
    except subprocess.CalledProcessError:
        beats = []
    return summarize(rows,duration,beats)


def summarize(rows,duration,beats):
    # Ignore a sustained, nearly uniform tail only after a distinct scene change.
    end = duration
    for row in reversed(rows):
        if row['contrast']>21:
            break
        if row['delta']>25 and row['t']>duration*.55 and duration-row['t']>.85:
            end = row['t']
            break
    active = [r for r in rows if r['t']<end]
    threshold = max(17,float(np.median([r['delta'] for r in active]))*3.4)
    changes = []
    for i,r in enumerate(active):
        if r['delta']<threshold or not .25<r['t']<end-.25:
            continue
        if changes and r['t']-active[changes[-1]]['t']<.36:
            if r['delta']<=active[changes[-1]]['delta']:
                continue
            changes.pop()
        changes.append(i)
    cues = []
    for i in changes:
        r = active[i]
        a,b = i,i
        while a and r['t']-active[a]['t']<.23 and active[a-1]['delta']>threshold*.45:
            a-=1
        while b+1<len(active) and active[b]['t']-r['t']<.23 and active[b+1]['delta']>threshold*.45:
            b+=1
        near = [v for v in active[max(0,a-8):b+2] if r['t']-.4<=v['t']]
        drift = max(near,key=lambda v:abs(v['dx'])+abs(v['dy']))
        ink = [v['ink'] for v in near if v['ink']]
        if (sum(v['height']>.58 for v in ink)>=3
                and max(v['height'] for v in ink)-min(v['height'] for v in ink)>.12
                and all(r['t']-c['t']>2 for c in cues if c['kind']=='type-window')):
            kind = 'type-window'
        elif max(v['light'] for v in near)>198 and max(v['light'] for v in near)-min(v['light'] for v in near)>80:
            kind = 'wash'
        elif abs(drift['dx'])>.026:
            kind = 'left' if drift['dx']<0 else 'right'
        elif abs(drift['dy'])>.026:
            kind = 'up' if drift['dy']<0 else 'down'
        else:
            kind = 'rack' if b>a+1 else 'match'
        # Locate the peak within the change to estimate acceleration and braking.
        peak=(i-a)/max(1,b-a)
        curve="accelerate" if peak>.67 else "brake" if b>a and peak<.33 else "smooth"
        evidence=min(1,r["delta"]/max(1,threshold*2))
        cues.append(dict(curve=curve,confidence=round(evidence,3),t=r['t'],kind=kind,duration=max(5,min(14,round((active[b]['t']-active[a]['t'])*FPS)+4)),
                         beat=any(abs(v/FPS-r['t'])<.11 for v in beats)))
    keys = []
    for r in active:
        if keys and r['t']-keys[-1]['t']<.12:
            continue
        keys.append(dict(t=r['t'],dx=r['dx'],dy=r['dy'],ink=r['ink']))
    return dict(version=VERSION,frames=len(rows),seconds=round(duration,5),active=end,
                cues=cues,keys=keys,accents=len(beats))


def extract(path,cache=None):
    from reference_library import cached_digest
    cache = cache or Path(__file__).parent/'.cache'/'references'
    cache.mkdir(parents=True,exist_ok=True)
    target = cache/(cached_digest(path,cache)+f'.frames{VERSION}.json')
    if target.is_file():
        try:
            data = json.loads(target.read_bytes())
            if data.get('version')==VERSION and data['active']>0 and 'keys' in data and 'cues' in data:
                return data
        except (ValueError,KeyError,AttributeError,TypeError):
            pass
    print('Scanning reference frames:',path.name,flush=True)
    data = scan(path)
    atomic(target,json.dumps(data).encode())
    return data

def anchors(plan,observations):
    """Translate source observations to edited time, including removed spans."""
    candidates = [(t,'music beat',3) for t in plan['music_beats']]
    candidates.extend((c['frame'],'phrase',2) for c in plan['captions'])
    cursor = 0
    for a,b in plan['spans']:
        if cursor:
            candidates.append((cursor,'edit join',6))
        previous = None
        for obs in observations:
            src = round(obs['t']*FPS)
            if not a<=src<b:
                continue
            t = cursor+src-a
            if previous:
                if obs.get('turn') and not previous.get('turn'):
                    candidates.append((t,'head turn',4))
                hands = obs.get('hands',[])
                before = previous.get('hands',[])
                if hands and (not before or min(math.dist(p,q) for p in hands for q in before)>.1):
                    candidates.append((t,'hand movement',4))
                if abs(obs['light']-previous['light'])>32:
                    candidates.append((t,'lighting change',3))
            previous = obs
        cursor += b-a
    wave = np.asarray(plan.get('waveform',[]))
    if len(wave):
        candidates.extend((int(t),'audio accent',2) for t in np.flatnonzero(np.diff(wave)>=3)+1)
    return candidates


def map_events(plan,data,observations,allow_text):
    points = anchors(plan,observations)
    total = plan['frames']
    events = []
    for cue in data['cues']:
        target = round(cue['t']*total/data['active'])
        options = [(weight+2*(cue['beat'] and reason in ('music beat','audio accent'))-abs(t-target)*.46,
                    t,reason) for t,reason,weight in points if abs(t-target)<=9]
        _,t,reason = max([(0,target,'reference timing'),*options])
        t = round(t)
        if t<6 or t+cue['duration']>=total:
            continue
        kind = cue['kind']
        if kind=='type-window':
            if not allow_text or not any(abs(c['frame']-t)<FPS for c in plan['captions']):
                kind = 'iris'
        if kind=='match' and reason!='edit join':
            kind = 'push'
        if events and t-events[-1]['frame']<18:
            if kind!='type-window' or events[-1]['kind']=='type-window':
                continue
            events.pop()
        events.append(dict(frame=t,kind=kind,reason=reason,reference_time=cue['t'],
                           duration=cue['duration'],curve=cue.get('curve','smooth'),confidence=cue.get('confidence')))
    for current,nxt in zip(events,events[1:]):
        current['duration'] = min(current['duration'],(nxt['frame']-current['frame'])//2)
    return events


def apply(plan,style,observations,allow_text):
    data = style['blueprint']
    events = map_events(plan,data,observations,allow_text)
    if style.get("mode")=="Single reference":
        # A missing word or join should not introduce a different effect.
        kinds={cue["t"]:cue["kind"] for cue in data["cues"]}
        events=[e for e in events if e["kind"]==kinds[e["reference_time"]]]
    fixed=[e for e in plan.get('events',[]) if e.get('locked') or e.get('reason') in ('manual','saved reference')]
    events=[e for e in events if all(abs(e['frame']-f['frame'])>=18 for f in fixed)]
    motion=data.get('Motion',data)
    donors={src["reference"]:data.get(role,data) for role,src in style.get("sources",{}).items()
            if role in ("Pacing","Motion","Captions")}
    for e in events:
        section=next((s for s in style.get("sections",[]) if s["frame"]<=e["frame"]<s["end"]),{})
        name=section.get("reference")
        donor=donors.get(name,motion)
        e["motion_source"]=style.get("sources",{}).get("Pacing",{}).get("reference")
        if donor is data or not donor["cues"] or e["kind"]=="type-window":
            continue
        phase=e["reference_time"]/data["active"]
        cue=min(donor["cues"],key=lambda c:abs(c["t"]/donor["active"]-phase))
        if abs(cue["t"]/donor["active"]-phase)>.12 or cue["kind"] in ("match","type-window"):
            continue
        e.update(kind=cue["kind"],motion_time=cue["t"],curve=cue.get("curve","smooth"),
                 confidence=cue.get("confidence"),motion_source=name if name in donors else style.get("sources",{}).get("Motion",{}).get("reference","Saved motion"),
                 duration=min(e["duration"],cue["duration"]))
    plan['events']=sorted(fixed+events,key=lambda e:e['frame'])
    data=data.get('Captions',data)
    total = plan['frames']
    keys = data['keys']
    # Translate ink and motion into portrait-safe values at actual phrase boundaries.
    for caption in plan['captions']:
        at = caption['frame']*data['active']/total
        shapes = [r['ink'] for r in keys if at-.14<=r['t']<=at+.35 and r['ink']]
        if len(shapes)>=2:
            n=min(3,len(shapes)//2)
            def center(group):
                return {k:float(np.median([s[k] for s in group])) for k in ('x','y','height')}
            first,last = center(shapes[:n]),center(shapes[-n:])
            caption["entrance_ticks"]=max(3,min(10,round(len(shapes)*1.6)))
            if abs(last['x']-first['x'])>.11:
                caption['slide_sign']=1 if last['x']>first['x'] else -1
                caption['reference_motion']='slide'
            elif last['height']>first['height']*1.16:
                caption['reference_motion']='pop'
            elif last['y']<first['y']-.04:
                caption['reference_motion']='lift'
    for title in plan['titles']:
        at = title['frame']*data['active']/total
        local = [r for r in keys if abs(r['t']-at)<.36 and r['ink']]
        if len(local)<2:
            continue
        ink=dict(min(local,key=lambda r:abs(r['t']-at))['ink'])
        ink['rgb']=np.median([r['ink']['rgb'] for r in local],axis=0).round().astype(int).tolist()
        title['design'] = dict(rgb=ink['rgb'],height=min(410,max(190,round(ink['height']*900))),
                               x=max(.39,min(.61,ink['x'])),y=max(.16,min(.33,ink['y'])),
                               drift=max(-1,min(1,sum(r['dx'] for r in local)*12)))
    # Smooth restrained pushes from motion intensity, retaining the user zoom track.
    data=motion
    keys=data['keys']
    camera = {}
    for i,key in enumerate(keys):
        local = keys[max(0,i-2):i+3]
        power = np.mean([math.hypot(r['dx'],r['dy']) for r in local])
        tick = min(total-1,round(key['t']*total/data['active']))
        camera[tick] = round(min(.045,float(power)*1.6),4)
    plan['reference_zoom'] = list(map(list,camera.items()))
    plan['blueprint_version'] = VERSION
    data=style["blueprint"]
    return (f"Frame Blueprint measured {data['frames']} frames, used {data['active']:.2f}s "
            f"and mapped {len(events)} of {len(data['cues'])} changes.")


def window_masks(work,plan,style):
    from short_type import title_masks
    windows = []
    for e in plan['events']:
        if e['kind']!='type-window' or e.get('covered'):
            continue
        t = e['frame']
        caption = min(plan['captions'],key=lambda c:abs(c['frame']-t),default=None)
        if caption and abs(caption['frame']-t)<FPS and caption['text'].strip():
            word = max(caption['text'].split(),key=len)
            windows.append(dict(frame=t,end=t+1,word=word[:24]))
    return {t:mask for t,mask,_ in title_masks(work,style,windows,1080)}


def smooth_mask(old,new,old_image,image):
    """Warp the previous confidence map towards the current pose before blending."""
    def gray(frame):
        return cv2.resize(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY),(72,128),interpolation=cv2.INTER_AREA)
    a,b = gray(old_image),gray(image)
    if cv2.norm(a,b,cv2.NORM_L1)/a.size>24:
        return new
    flow = cv2.calcOpticalFlowFarneback(b,a,None,.5,2,13,2,5,1.1,0)
    flow = cv2.resize(flow,(288,512))*4
    flow[:,:,0] += np.arange(288,dtype='f')
    flow[:,:,1] += np.arange(512,dtype='f')[:,None]
    aligned = cv2.remap(old,flow,None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    return np.where(abs(new-aligned)>.32,new,cv2.addWeighted(new,.72,aligned,.28,0))


def title_fit(title,matte,left,top,width,height,ratio):
    """Prefer the designed placement, then search smaller safe bands once per shot."""
    h,w = matte.shape
    def visibility(x,y,shape):
        region = matte[y:y+shape.shape[0],x:x+shape.shape[1]]
        return float(((1-np.clip((region-.15)/.68,0,1))*shape).sum()/max(1,shape.sum()))

    best = visibility(left,top,cv2.resize(title,(width,height)))
    choice = (1,None,None)
    for scale in (1,.78,.56,.42):
        if best>=.78:
            break
        tw,th = max(1,round(width*scale)),max(1,round(height*scale))
        if th<54*ratio:
            break
        shape = cv2.resize(title,(tw,th))
        for y in (round(106*ratio),round(270*ratio),round(420*ratio)):
            if y+th>h:
                continue
            for anchor in (.5,.08,.92):
                x = round((w-tw)*anchor)
                if x<40*ratio or x+tw>w-40*ratio:
                    continue
                # Favor headroom over the moving shoulder line when both are readable.
                score = visibility(x,y,shape) - (y/ratio-106)*.0008
                if score>best+.04:
                    best = score
                    choice = (scale,anchor,y)
    return choice


def title_color(rgb,region,bg,shape):
    """Lift or deepen the sampled ink once, without color flicker across frames."""
    mask = np.uint8((shape>128)&(bg>.6))
    light = cv2.mean(cv2.cvtColor(region,cv2.COLOR_BGR2GRAY),mask=mask)[0]
    ink = np.array(rgb,dtype=float)
    level = ink @ [.299,.587,.114]
    if abs(level-light)<80:
        if light<128:
            ink += (255-ink)*((light+90-level)/(255-level))
        else:
            ink *= (light-90)/level
    return np.rint(ink).astype(int).tolist()
