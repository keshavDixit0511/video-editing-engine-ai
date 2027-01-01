"""Opt-in per-machine comparison. Transfers count toward the measured cost."""
from time import perf_counter
from statistics import median
import subprocess
import cv2
import numpy as np
import psutil


def resources(width):
    """Reserve memory for the UI and limit simultaneous 4K frame buffers."""
    cores=psutil.cpu_count(logical=True) or 4
    free=psutil.virtual_memory().available
    tight=free<max(1500*2**20,width*(width*16//9)*100)
    limit=max(1,min(2 if tight else 6,cores//2))
    return dict(threads=limit,low_memory=tight)


def decoder(cmd):
    """Choose CUDA only when a sample matches the software output byte for byte."""
    gpu=cmd.copy()
    pos=gpu.index("-i")
    gpu[pos:pos]=["-hwaccel","cuda"]
    results=[]
    for candidate in (cmd,gpu):
        sample=candidate.copy()
        sample[sample.index("-frames:v")+1]="24"
        sample[sample.index("rawvideo")]="hash"
        start=perf_counter()
        try:
            run=subprocess.run(sample,capture_output=True,timeout=12)
        except (OSError,subprocess.TimeoutExpired):
            return cmd
        if run.returncode or not run.stdout.startswith(b"SHA256="):
            return cmd
        results.append((run.stdout,perf_counter()-start))
    (a,cpu_time),(b,gpu_time)=results
    return gpu if a==b and gpu_time<cpu_time*.9 else cmd


class Compute:
    def __init__(self,enabled,canvas):
        self.enabled=set()
        self.validated=set()
        self.metrics={}
        self.status="disabled"
        if not enabled:
            return
        if psutil.virtual_memory().available<2*1024**3:
            self.status="skipped: less than 2 GiB free RAM"
            return
        try:
            try:
                result=subprocess.run(["nvidia-smi","--query-gpu=memory.free","--format=csv,noheader,nounits"],
                                      capture_output=True,text=True,timeout=3)
                if not result.returncode and min(map(int,result.stdout.split()))<max(768,canvas[0]*canvas[1]*140//2**20):
                    self.status="skipped: insufficient free video memory"
                    return
            except (ValueError,OSError,subprocess.TimeoutExpired):
                pass
            cv2.ocl.setUseOpenCL(True)
            if not cv2.ocl.useOpenCL():
                self.status="skipped: OpenCL unavailable"
                return
            w,h=canvas
            frame=np.random.default_rng(123).integers(0,256,(h,w,3),np.uint8)
            matrix=np.float32([[1.032,0,-9],[0,1.032,-12]])
            lut=np.tile(np.arange(255,-1,-1,dtype=np.uint8)[:,None,None],(1,1,3))
            self.test("crop",lambda x:cv2.warpAffine(x,matrix,canvas,borderMode=cv2.BORDER_REPLICATE),frame)
            self.test("grade",lambda x:cv2.LUT(x,lut),frame)
            # Use genuinely different inputs, as in the skin-protection pass.
            toned=cv2.LUT(frame,lut)
            self.test("blend",lambda x:cv2.addWeighted(x,.6,toned,.4,0),frame)
        except (cv2.error,MemoryError):
            self.enabled.clear()
            self.status="benchmark failed: using CPU"
            for entry in self.metrics.values():
                entry["selected"]=False
        else:
            self.status="tested: "+cv2.ocl.Device_getDefault().name()

    def test(self,name,fn,frame):
        # Interleave samples and charge device transfers and the destination copy.
        # A mismatch on any sample disqualifies that operation.
        times=[[],[]]
        match=True
        scratch=np.empty_like(frame) if name!="crop" else None
        for iteration in range(6):
            for gpu in (False,True):
                start=perf_counter()
                if gpu:
                    out=fn(cv2.UMat(frame)).get()
                    if scratch is not None:
                        np.copyto(scratch,out)
                        out=scratch
                else:
                    expected=fn(frame)
                elapsed=perf_counter()-start
                if iteration:
                    times[gpu].append(elapsed)
            match=match and np.array_equal(expected,out)
        cpu,device=map(median,times)
        self.metrics[name]=dict(cpu_ms=round(cpu*1000,3),gpu_ms=round(device*1000,3),matched=match,
                                samples=len(times[0]),selected=bool(match and device<cpu*.9))
        if match and device<cpu*.9:
            self.enabled.add(name)

    def run(self,name,fn,frame,*args,**kwargs):
        if name in self.enabled:
            try:
                result=fn(cv2.UMat(frame),*args).get()
                # Test the actual source size and transform as well as the synthetic benchmark.
                if name not in self.validated:
                    expected=fn(frame,*args,**kwargs)
                    if not np.array_equal(result,expected):
                        self.enabled.discard(name)
                        self.metrics[name].update(selected=False,source_match=False)
                        return expected
                    self.validated.add(name)
                    self.metrics[name]["source_match"]=True
                if "dst" in kwargs:
                    np.copyto(kwargs["dst"],result)
                    return kwargs["dst"]
                return result
            except (cv2.error,MemoryError):
                self.enabled.discard(name)
        return fn(frame,*args,**kwargs)


class Stabilizer:
    """Estimate background translation, reject incoherent motion and smooth jitter."""
    def __init__(self):
        self.gray=None
        self.angle=0.
        self.offset=np.zeros(2)
        self.last=-1

    def update(self,image,t,jump):
        height,width=image.shape[:2]
        thumb=cv2.resize(image,(max(32,round(300*width/max(height,width))),
                               max(32,round(300*height/max(height,width)))))
        gray=cv2.cvtColor(thumb,cv2.COLOR_BGR2GRAY)
        if jump or self.gray is None or cv2.absdiff(gray,self.gray).mean()>30:
            self.offset[:]=0
            self.angle=0.
            self.last=t
        elif not np.array_equal(self.gray,gray):
            mask=np.full_like(gray,255)
            h,w=gray.shape
            mask[h//5:4*h//5,w//4:3*w//4]=0
            pts=cv2.goodFeaturesToTrack(self.gray,72,.015,5,mask=mask)
            decay=.78**max(.1,t-self.last)
            self.offset*=decay
            self.angle*=decay
            if pts is not None:
                moved,ok,error=cv2.calcOpticalFlowPyrLK(self.gray,gray,pts,None,winSize=(15,15),maxLevel=2)
                good=((ok>0)&(error<16)).ravel()
                offsets=(moved-pts)[good,0]
                if len(offsets)>=8:
                    delta=np.median(offsets,axis=0)
                    if np.median(np.linalg.norm(offsets-delta,axis=1))<1.7 and np.linalg.norm(delta)<16:
                        self.offset=np.clip(self.offset-delta/[w,h],-.024,.024)
                        # Estimate small roll from background flow around its centroid.
                        p=pts[good,0]
                        p=p-p.mean(axis=0)
                        radius=(p*p).sum(axis=1)
                        far=radius>min(w,h)**2*.05
                        if far.sum()>=8:
                            flow=offsets-offsets.mean(axis=0)
                            angular=((p[:,0]*flow[:,1]-p[:,1]*flow[:,0])[far]/radius[far])
                            roll=np.median(angular)
                            if np.median(np.abs(angular-roll))<.005 and abs(roll)<.035:
                                self.angle=float(np.clip(self.angle+np.degrees(roll),-.85,.85))
            self.last=t
        self.gray=gray
        return self.offset
