"""Estimate visual rhythm and caption-like regions without copying any reference assets."""
import subprocess
from tempfile import TemporaryFile
import re
from collections import Counter

import cv2
import numpy as np


def timing(path,log):
    cuts=[]
    for t in re.findall(r"pts_time:\s*([.\d]+)",log):
        t=float(t)
        if .17<t<45 and (not cuts or t-cuts[-1]>.18):
            cuts.append(round(t,3))
    from short_sound import accents,sample as sound
    beats=[]
    audio=subprocess.check_output(["ffprobe","-v","error","-select_streams","a:0","-show_entries",
           "stream=index","-of","csv=p=0",str(path)])
    if audio.strip():
        try:
            beats=accents(sound(path,45,8000))
        except subprocess.CalledProcessError:
            pass
    return cuts,beats


def text_band(frame, gray):
    # Look for a baseline of high-contrast letter shapes. Prefer centered rows.
    h,w = gray.shape
    local = cv2.blur(gray,(17,17))
    strokes = cv2.absdiff(gray,local)
    mask = cv2.threshold(strokes,45,255,cv2.THRESH_BINARY)[1]
    boxes = cv2.connectedComponentsWithStats(mask,8)[2][1:]
    rows = {}
    for x,y,b,d,n in boxes:
        if not (6 <= d <= h*.13 and 2 <= b < w*.32 and .12 <= n/(b*d) <= .98):
            continue
        if .13 < (y+d)/h < .88:
            rows.setdefault(round((y+d)/6),[]).append((x,y,b,d))
    best, result = 0, None
    for row in rows.values():
        if len(row) < 4:
            continue
        x,y,b,d = np.array(row).T
        left,right = min(x),max(x+b)
        if right-left < w*.2 or np.std(d)/np.mean(d) > .5:
            continue
        score = np.median(d)*min(len(row),12)*(1-abs((left+right)/w-1))
        if score > best:
            best = score
            top,bottom = min(y), max(y+d)
            result = (float((top+bottom)/(2*h)),float(np.median(d)/h),
                      frame[top:bottom,left:right][mask[top:bottom,left:right]>0])
    return result


def sample(path):
    # FFmpeg handles phone rotation and variable frame rates.
    # Decode each source once. Split off a second output for scene timing at
    # native cadence and keep the original 5 fps stream for style measurement.
    cmd = ["ffmpeg","-nostdin","-v","info","-nostats","-threads","3","-i",str(path),"-t","45","-vf",
           "fps=5,scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2",
           "-pix_fmt","bgr24","-f","rawvideo","pipe:1",
           "-t","45","-an","-vf","scale=160:160:force_original_aspect_ratio=decrease,select='gt(scene,0.26)',showinfo",
           "-f","null","-"]
    cuts, motion, bands, colors, text_colors = [], [], [], [], []
    import floral
    petals=[]
    path_motion=[]
    text_times=[]
    last = None
    luminance, contrast, tint, zooms, shifts, widths = [],[],[],[],[],[]
    # showinfo can exceed a Windows pipe buffer before the next video frame.
    with TemporaryFile() as log, subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=log) as proc:
        i = 0
        while True:
            buf = proc.stdout.read(270*480*3)
            if not buf:
                break
            frame = np.frombuffer(buf,np.uint8).reshape(480,270,3)
            petals.append(floral.thumbnail(frame))
            gray = cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
            thumb = cv2.resize(gray,(54,96),interpolation=cv2.INTER_AREA)
            if last is not None:
                change = float(cv2.absdiff(last,thumb).mean())
                motion.append(change)
                if 2 < change < 31 and i%2==0:
                    pts=cv2.goodFeaturesToTrack(last,45,.035,4)
                    if pts is not None and len(pts)>=6:
                        dst,ok,_=cv2.calcOpticalFlowPyrLK(last,thumb,pts,None,winSize=(11,11),maxLevel=2)
                        good=ok.ravel()>0
                        if good.sum()>=6:
                            transform,_=cv2.estimateAffinePartial2D(pts[good],dst[good])
                            if transform is not None:
                                zooms.append(abs(np.linalg.norm(transform[0,:2])-1))
                                shifts.append(abs(transform[0,2])/54)
                                path_motion.append([round(i/5,2),round(float(np.linalg.norm(transform[0,:2])-1),4),
                                                    round(float(transform[0,2]/54),4),round(float(transform[1,2]/96),4)])
                if change > 31 and (not cuts or i/5-cuts[-1] >= .39):
                    cuts.append(i/5)
            if i%2 == 0:
                valid=gray>9
                if valid.any():
                    luminance.append(float(gray[valid].mean()))
                    contrast.append(float(gray[valid].std()))
                    tint.append(frame[valid].mean(0))
                band = text_band(frame, gray)
                if band:
                    bands.append(band[:2])
                    text_times.append(i/5)
                    text_colors.append(band[2])
                    widths.append(len(band[2])/max(1,(band[1]*480)**2))
                colors.append(frame[::7,::7].reshape(-1,3))
            last = thumb
            i += 1
        proc.wait()
        log.seek(0)
        details=log.read().decode(errors="replace")
    if proc.returncode or not colors:
        raise SystemExit(f"Couldn't read reference video: {path.name}")
    precise,accents=timing(path,details)
    cuts=precise or cuts
    pace = float(np.median(np.diff([0]+cuts+[i/5]))) if cuts else min(4.2,i/5)
    speed = float(np.median(motion)) if motion else 0
    if len(bands) >= 3:
        mid, size = np.median(bands,axis=0)
    else:
        mid,size = .69,.043
    # Ignore most skin tones. Prefer a recurring saturated highlight in the text band.
    accent = None
    for chunks in (text_colors,colors):
        if not chunks:
            continue
        samples = np.concatenate(chunks).reshape(-1,1,3)
        hsv = cv2.cvtColor(samples,cv2.COLOR_BGR2HSV).reshape(-1,3)
        hsv = hsv[(hsv[:,1]>90)&(hsv[:,2]>154)&((hsv[:,0]>20)|(hsv[:,0]<6))]
        if len(hsv) < 45:
            continue
        hue = Counter((hsv[:,0]//6).tolist()).most_common(1)[0][0]*6+3
        cluster=hsv[abs(hsv[:,0].astype(int)-hue)<=3]
        sat,value=np.median(cluster[:,1:],axis=0).round().astype(int)
        accent = cv2.cvtColor(np.uint8([[[hue,sat,value]]]),cv2.COLOR_HSV2RGB)[0,0].tolist()
        break
    # Measure vertical travel of the detected text band between samples.
    drift=float(np.median(np.abs(np.diff([float(t[0]) for t in bands])))) if len(bands)>=4 else 0
    heights=[float(b[1]) for b in bands]
    travel=[abs(row[1])+abs(row[2])+abs(row[3]) for row in path_motion]
    bursts=[sum(1 for j,m in enumerate(motion) if abs((j+1)/5-t)<=.21 and m>15) for t in cuts]
    return dict(floral=floral.detect(petals),text_occupancy=round(len(text_times)/max(1,(i+1)//2),3),
                text_hierarchy=round(float(np.percentile(heights,90)/max(.001,size)),2) if heights else 1,
                transition_window=round(float(np.median(bursts or [1]))*.2,2),
                acceleration=round(float(np.median(np.abs(np.diff(travel)))),4) if len(travel)>1 else 0,
                brightness_range=round(float(np.ptp(np.percentile(luminance or [120],[10,90]))),1),
                motion_samples=path_motion,caption_travel=round(drift,4),reference=path.name, seconds=i/5, cuts=cuts, shot=round(pace,2),
                onset_rate=round(len(accents)/(i/5),3),
                cut_on_sound=round(sum(any(abs(t*30-b)<=3 for b in accents) for t in cuts)/max(1,len(cuts)),3),
                light=round(float(np.median(luminance or [120])),1),
                contrast=round(float(np.median(contrast or [51])),1),
                bgr=np.round(np.median(tint or [[120]*3],axis=0),1).tolist(),
                zoom=round(float(np.percentile(zooms or [0],80)),3),
                slide=round(float(np.percentile(shifts or [0],85)),3),
                density=round(float(np.median(widths or [3])),2),
                motion=round(speed,2), caption_samples=len(bands), caption_y=round(float(mid),3),
                text_height=round(float(size),3), accent=accent)


def combine(profiles):
    def median(field):
        return float(np.median([p[field] for p in profiles]))
    shot = float(np.clip(median("shot"),1.1,4.2))
    motion = median("motion")
    accent = next((p["accent"] for p in profiles if p["accent"]),[255,215,65])
    height = median("text_height")
    y = median("caption_y")
    travel=max(p.get("caption_travel",0) for p in profiles)
    motion_type="lift" if travel>.028 else ("pop" if shot<1.7 else "steady")
    return dict(shot=round(shot,2), caption_motion=motion_type, accent=accent, words=2 if height>.052 or shot<1.8 else 3,
                typeface="Impact" if median("density")>4 else "Segoe UI Black",
                font=int(np.clip(height*2350,82,114)), punch=round(float(np.clip(.043+motion*.002+median("zoom")*.65,.05,.118)),3),
                # Leave the face clear and keep the main caption out of app controls.
                caption_y=round(float(np.clip(y if y>.48 else .66,.57,.745)),3),
                title_interval=round(max(3.8,shot*1.9),2),
                transition="whip" if median("slide")>.06 or motion>10 else ("wipe" if shot<2 else "push"),
                measurements=profiles)
