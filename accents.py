"""Small procedural overlays. Positions use the same safe space as captions."""
import cv2
import numpy as np

SHAPES=("Arrow","Check","Cross","Ring","Target","Burst","Bars","Trend","Brackets","Chevron","Signal","Orbit","Waveform","Progress","Timeline","Compare")
COLORS={"Match":None,"Gold":(65,201,255),"Coral":(104,97,255),"Mint":(175,250,94),
        "Ice":(255,217,111),"White":(255,255,255)}
ENTRIES=("Scale","Slide","Fade","Spin")
SLOTS={"Left":(184,818),"Right":(836,818),"High":(510,300),"Low":(510,1280)}


def draw(frame,item,age,hue,free):
    shape=item["shape"]
    entry=item["entry"]
    ink=COLORS[item["color"]] or hue
    x,y=SLOTS[item["slot"]]
    box=(x-112,y-112,x+112,y+112)
    if not free(box):
        return
    factor=frame.shape[1]/1080
    l,top,r,b=[round(v*factor) for v in box]
    tile=frame[top:b,l:r]
    layer=tile.copy()
    u=min(1,(age+1)/8,(29-age)/6)
    size=.72+.28*u if entry=="Scale" else 1
    angle=(1-u)*2 if entry=="Spin" else 0
    shift=round((1-u)*21) if entry=="Slide" else 0
    c,s=np.cos(angle)*size,np.sin(angle)*size

    def point(a,b):
        return (round((112+c*a-s*b)*factor),round((112+shift+s*a+c*b)*factor))

    def line(*points):
        poly=np.int32([point(a,b) for a,b in points])
        cv2.polylines(layer,[poly],False,(26,21,18),round(16*factor),cv2.LINE_AA)
        cv2.polylines(layer,[poly],False,ink,round(9*factor),cv2.LINE_AA)

    if shape=="Arrow":
        d=-1 if item["slot"]=="Right" else 1
        line((-65*d,32),(60*d,-30))
        line((11*d,-47),(60*d,-30),(42*d,20))
    elif shape=="Check":
        line((-59,0),(-19,42),(60,-45))
    elif shape=="Cross":
        for d in (-1,1):
            line((-45,d*45),(45,-d*45))
    elif shape in ("Ring","Target"):
        for r in ([62,31] if shape=="Target" else [62]):
            cv2.circle(layer,point(0,0),round(r*size*factor),(25,20,18),round(14*factor),cv2.LINE_AA)
            cv2.circle(layer,point(0,0),round(r*size*factor),ink,round(8*factor),cv2.LINE_AA)
    elif shape=="Burst":
        for a in np.arange(8)*np.pi/4:
            line(*[(np.cos(a)*r,np.sin(a)*r) for r in (34,70)])
    elif shape=="Progress":
        cv2.ellipse(layer,point(0,0),(px:=round(62*factor*size),px),-90,0,360*min(1,(age+1)/24),ink,round(10*factor),cv2.LINE_AA)
    elif shape=="Timeline":
        line((-70,0),(70,0))
        for j in range(4):
            if age>=j*4:
                cv2.circle(layer,point(j*44-66,0),round(10*factor),ink,-1,cv2.LINE_AA)
                line((j*44-66,0),(j*44-66,35*(-1)**j))
    elif shape=="Compare":
        for j,height in enumerate((49,86)):
            x1=j*64-50
            cv2.rectangle(layer,point(x1,48),point(x1+36,48-height*min(1,(age+1)/12)),ink,-1,cv2.LINE_AA)
        line((-64,52),(64,52))
    elif shape=="Signal":
        for r in (25,45,65):
            line(*[(r*np.sin(a),32-r*np.cos(a)) for a in np.linspace(-.92,.92,19)])
        line((-3,43),(3,43))
    elif shape=="Orbit":
        turn=age*.15
        line(*[(64*np.cos(a),37*np.sin(a)) for a in np.linspace(turn,turn+5.4,36)])
        cv2.circle(layer,point(64*np.cos(turn),37*np.sin(turn)),max(1,round(11*factor)),ink,-1,cv2.LINE_AA)
        line((-9,0),(9,0))
    elif shape=="Waveform":
        for i in range(7):
            height=9+40*abs(np.sin(i*.86-age*.18))
            line((i*20-60,-height),(i*20-60,height))
    elif shape=="Bars":
        for i in range(5):
            line((i*23-46,45),(i*23-46,26-i*19))
    elif shape=="Trend":
        line((-60,42),(-23,-9),(8,18),(58,-44))
    elif shape=="Brackets":
        for d in (-1,1):
            line((d*29,-50),(d*53,-50),(d*53,50),(d*29,50))
    else:
        for b in (-22,20):
            line((-54,b-17),(0,b+17),(54,b-17))
    alpha=u if entry=="Fade" else min(1,u*2)
    cv2.addWeighted(layer,alpha,tile,1-alpha,0,dst=tile)
    return box
