"""Rule-based flower detection, timing and compositing checks without downloads."""
import unittest

import cv2
import numpy as np

import floral
import short_timeline
from reference_library import template
from test_reference_library import ref


class Flowers(unittest.TestCase):
    def test_pulsing_petals(self):
        y,x=np.mgrid[:96,:96]
        base=np.uint8(np.where((x-48)**2+(y-49)**2<37**2,115,27))
        background=cv2.merge((base//3,base//2,base))
        frames=[]
        for i in range(30):
            texture=cv2.resize(floral.flower(i%4),(85,85))
            pic=background.copy()
            x0=(i*7)%11
            roi=pic[5:90,x0:x0+85]
            cv2.addWeighted(roi,1,texture,.64,0,dst=roi)
            frames.append(pic)
        result=floral.detect(frames)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["petals"],4)
        self.assertIsNone(floral.detect([frames[0]]*30))

    def test_no_flowers_for_uniform_flashes_or_text(self):
        images=[]
        for i in range(30):
            frame=np.full((96,96,3),45+3*i,np.uint8)
            cv2.putText(frame,'TYPE',(0,34+i),cv2.FONT_HERSHEY_SIMPLEX,1,(12,15,240),4)
            images.append(frame)
        self.assertIsNone(floral.detect(images))
        self.assertIsNone(floral.detect([np.zeros_like(images[0])]*30))

    def test_schedule_and_template(self):
        plan=dict(frames=60,music_beats=[12,24,36,48],captions=[],events=[],cutaways=[])
        floral.arrange(plan,dict(times=[0,.4,.8],intensity=.53))
        effect=plan["flowers"]
        self.assertEqual(effect["ticks"],[0,12,24,36,48,60])
        floral.validate(effect,60)
        for ticks in ([2,60],[0,2,2,60],[0,70],[]):
            with self.assertRaises(SystemExit):
                floral.validate(dict(effect,ticks=ticks),60)
        style=ref("reference")[1]
        style["look"]="clean"
        result=template(dict(style=style,timeline=plan))
        self.assertEqual(result["measurements"][0]["floral"]["intensity"],.53)

    def test_preserve_quiet_opening(self):
        sound=np.zeros((90,1600),np.int16)
        sound[18:]=1000
        spans,*_=short_timeline.plan(sound,dict(manual=True,preserve_timing=True,segments=[]),3)
        self.assertEqual([tuple(s) for s in spans],[(0,90)])

    def test_paint_is_repeatable_and_protects_eyes(self):
        fx=floral.Exposure(dict(ticks=[0,15,30,45],intensity=.6),True)
        image=np.full((320,180,3),90,np.uint8)
        a=fx.paint(image,19,None,None)
        b=fx.paint(image,19,np.float32([[.22,.45],[.4,.45]]),None)
        self.assertTrue(np.any(a!=b))
        self.assertLess(b[122:165,25:80].mean(),a[122:165,25:80].mean())
        np.testing.assert_array_equal(fx.paint(image,19,None,None),a)
        self.assertTrue((image==90).all())
