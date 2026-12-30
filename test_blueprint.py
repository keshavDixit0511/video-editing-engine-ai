"""Local regression tests for reference analysis, adaptation and compositing."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import blueprint as bp
import motion
import short_visuals


class BlueprintTests(unittest.TestCase):
    def test_stream_cache_and_tail(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/'take.avi'
            video=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'MJPG'),30,(160,90))
            self.assertTrue(video.isOpened())
            for i in range(120):
                f=np.full((90,160,3),128,np.uint8)
                if i<84:
                    f[:,:80]=240 if i<42 else 15
                    f[:,80:]=15 if i<42 else 240
                    cv2.putText(f,'GO',(30,65),cv2.FONT_HERSHEY_SIMPLEX,1.9,(10,10,165),6)
                video.write(f)
            video.release()
            with patch.object(bp,'sample',return_value=np.zeros(8000)):
                data=bp.extract(path,root)
            self.assertEqual(data['frames'],120)
            self.assertAlmostEqual(data['active'],2.8,places=2)
            self.assertAlmostEqual(data['cues'][0]['t'],1.4,places=2)
            self.assertTrue(any(r['ink'] for r in data['keys']))
            self.assertNotIn(str(root),json.dumps(data))
            with patch.object(bp,'scan',side_effect=AssertionError):
                self.assertEqual(data,bp.extract(path,root))

    def test_gesture_and_collision(self):
        plan=dict(frames=120,spans=[(10,30),(60,160)],music_beats=[],
                  captions=[dict(frame=42)],titles=[dict(frame=42)],events=[])
        obs=[dict(t=2,light=100),dict(t=2.8,light=100,turn=True)]
        cues=[dict(t=1.1,beat=False,kind='rack',duration=8),
              dict(t=1.5,beat=False,kind='type-window',duration=10)]
        keys=[dict(t=t,dx=.01,dy=0,ink=dict(rgb=[170,22,33],x=.4,y=.5,height=.4))
              for t in (1.3,1.5)]
        data=dict(active=4,frames=120,keys=keys,cues=cues)
        bp.apply(plan,dict(blueprint=data),obs,True)
        self.assertEqual(len(plan['events']),1)
        e=plan['events'][0]
        self.assertEqual((e['frame'],e['kind'],e['reason']),(44,'type-window','head turn'))
        self.assertEqual(plan['titles'][0]['design']['rgb'],[170,22,33])
        self.assertTrue(plan['reference_zoom'])
        self.assertFalse(any(e['kind']=='type-window' for e in bp.map_events(plan,data,obs,False)))

    def test_window_pixels(self):
        fx=motion.Transition()
        fx.windows={5:np.full((20,70),255,np.uint8)}
        event=dict(frame=5,kind='type-window',duration=10)
        outgoing=np.zeros((320,180,3),np.uint8)
        incoming=np.full_like(outgoing,230)
        fx.paint(outgoing,4,event)
        mid=fx.paint(incoming,8,event)
        self.assertGreater(mid[160,90,0],220)
        self.assertEqual(mid[0,0,0],0)
        self.assertTrue(fx.window_drawn)
        np.testing.assert_array_equal(fx.paint(incoming,15,event),incoming)

    def test_mask_scene_reset(self):
        old=np.zeros((512,288),'f')
        new=np.ones_like(old)
        pic=np.zeros((512,288,3),np.uint8)
        np.testing.assert_array_equal(bp.smooth_mask(old,new,pic,255-pic),new)
        np.testing.assert_array_equal(bp.smooth_mask(old,new,pic,pic),new)

    def test_occlusion_correction(self):
        camera=short_visuals.Camera(None,None,None,(1920,1080),{})
        camera.mask_input=np.zeros((512,288,3),np.uint8)
        camera.mask=np.zeros((512,288),'f')
        camera.mask[90:280]=1
        frame=np.zeros((1920,1080,3),np.uint8)
        design=dict(rgb=[200,20,30],x=.5,y=.33,height=190,drift=0)
        camera.layer(frame,np.full((100,400),255,np.uint8),5,400,design=design)
        self.assertLess(camera.title_fit[2],300)
        self.assertGreater(frame[:,:,2].max(),180)
        self.assertEqual(frame[380:].max(),0)


    def test_contrast(self):
        mask=np.ones((50,80),'f')
        shadow=np.full((50,80,3),62,np.uint8)
        original=[156,45,45]
        color=bp.title_color(original,shadow,mask,mask*255)
        self.assertGreater(np.dot(color,[.299,.587,.114]),145)
        self.assertGreater(color[0],color[1])
        self.assertEqual(bp.title_color(original,255-shadow,mask,mask*255),original)
