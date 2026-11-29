import unittest
from unittest.mock import Mock,patch
import numpy as np
import cv2
from pathlib import Path
from bot import Bot
from vision.game_vision import Vision,center
from gameplay.repair_manager import RepairManager

class FastCollectionTests(unittest.TestCase):
    def make_bot(self):
        b=Bot.__new__(Bot);b.frame=None;b.setup=False;b.setup_pending=None
        b.pending=None;b.sun_pending=None;b.sun_recent={};b.dry=False
        b.stats={'sun_clicks':0};b.controller=Mock();b.click=Mock();b.plant=Mock()
        b.vision=Mock();b.vision.overlay_blocks_board.return_value=False
        b.vision.suns.return_value=[(200,200),(400,300),(600,400)]
        b.repairs=Mock();b.repairs.next.return_value=None
        return b

    def test_all_visible_suns_clicked_without_counter_wait(self):
        b=self.make_bot();b.collect_suns({'sun':200},100)
        self.assertEqual(b.click.call_count,3)
        self.assertTrue(all(c.kwargs=={'fast':True} for c in b.click.call_args_list))
        b.collect_suns({'sun':200},100.1);self.assertEqual(b.click.call_count,3)
        b.collect_suns({'sun':200},101);self.assertEqual(b.click.call_count,6)

    def test_sun_confirmation_cannot_block_urgent_repair(self):
        b=self.make_bot();b.sun_pending=((200,200),200,99)
        b.repairs.next.return_value=(6,5,'pumpkin')
        with patch('bot.time.monotonic',return_value=100):
            b.fast_repair({'state':'active','sun':500,'_captured':99.5})
        b.plant.assert_called_once_with(6,5,'pumpkin',fast=True)
        b.click.assert_not_called();self.assertIsNone(b.sun_pending)

    def test_cached_active_frame_collects_suns_between_ocr(self):
        b=self.make_bot()
        with patch('bot.time.monotonic',return_value=100):
            b.fast_repair({'state':'active','sun':500,'_captured':99.5})
        self.assertEqual(b.click.call_count,3)

    def test_intermission_also_collects_between_ocr(self):
        b=self.make_bot()
        with patch('bot.time.monotonic',return_value=100):
            b.fast_repair({'state':'intermission','sun':500,'_captured':99.5})
        self.assertEqual(b.click.call_count,3)

    def test_preventive_retry_not_locked_for_thirty_seconds(self):
        r=RepairManager();v=Mock();v.cell_status.return_value='present'
        v.severe_pumpkin.return_value=True;v.ready.return_value=True
        key=(1,5,'pumpkin');r.last[key]=95
        with patch('gameplay.repair_manager.time.monotonic',return_value=100):
            self.assertIsNone(r.next(None,v,500))
        with patch('gameplay.repair_manager.time.monotonic',return_value=100.3):
            self.assertEqual(r.next(None,v,500),key)

class OccludedPumpkinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.vision=Vision()
    def test_partial_sprite_detection_rejects_earlier_damage(self):
        root=Path(__file__).resolve().parents[1]
        for stage in ('healthy','damage1','damage2','damage3'):
            sprite=cv2.imread(str(root/f'assets/pumpkin_{stage}.png'),-1)
            sprite=cv2.resize(sprite,None,fx=.79,fy=.79)
            h,w=sprite.shape[:2]
            for row in (1,6):
                for covered in (False,True):
                    frame=np.zeros((600,800,3),np.uint8);frame[:]=(40,170,50)
                    x,y=center(row,5);left=x-w//2;top=y-25
                    alpha=sprite[:,:,3:4]/255.
                    frame[top:top+h,left:left+w]=(sprite[:,:,:3]*alpha+frame[top:top+h,left:left+w]*(1-alpha)).astype(np.uint8)
                    # Simulate the bottom label and a zombie over the right edge.
                    frame[top+int(h*.78):top+h,left:left+w]=0
                    if covered:frame[top:top+h,left+int(w*.65):left+w]=80
                    self.assertEqual(self.vision.severe_pumpkin(frame,row,5),stage=='damage3',(stage,row,covered))


    def test_multiple_suns_including_bottom_row_at_all_scales(self):
        root=Path(__file__).resolve().parents[1]
        sprite=cv2.imread(str(root/'assets/sun_disc.png'),-1)
        for scale in (.7,.85,1.,1.15,1.3):
            sun=cv2.resize(sprite,None,fx=scale,fy=scale);h,w=sun.shape[:2]
            frame=cv2.imread(str(root/'assets/test_active_board.png'))
            expected=[(180,170),(550,360),(660,570)]
            for x,y in expected:
                left=x-w//2;top=y-h//2;alpha=sun[:,:,3:4]/255.
                frame[top:top+h,left:left+w]=(sun[:,:,:3]*alpha+frame[top:top+h,left:left+w]*(1-alpha)).astype(np.uint8)
            hits=self.vision.suns(frame)
            for x,y in expected:
                self.assertTrue(any(abs(a-x)<5 and abs(b-y)<5 for a,b in hits),(scale,x,y,hits))
