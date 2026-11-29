from pathlib import Path
import unittest
from unittest.mock import Mock, patch
import cv2
import numpy as np
import yaml
from vision.loot_detector import LootDetector, KINDS
from vision.game_vision import Vision, SEEDS
from gameplay.loot_manager import LootManager
from gameplay.planting_manager import PlantingManager

ROOT=Path(__file__).resolve().parents[1]


def composite(frame,sprite,x,y,scale):
    sprite=cv2.resize(sprite,None,fx=scale,fy=scale)
    h,w=sprite.shape[:2]
    alpha=sprite[:,:,3:4].astype(float)/255
    frame[y:y+h,x:x+w]=(sprite[:,:,:3]*alpha+frame[y:y+h,x:x+w]*(1-alpha)).astype(np.uint8)
    return x+w/2,y+h/2


class LootTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.detector=LootDetector()

    def test_known_sprites_composited_on_real_board(self):
        # Synthetic positives, not claimed to be recorded live drops.
        for scale in (.65,.83,1.15):
            frame=cv2.imread(str(ROOT/'assets/reference_board.png'))
            expected=[]
            for kind,(x,y) in zip(KINDS,[(600,140),(620,320),(610,470)]):
                sprite=cv2.imread(str(ROOT/f'assets/loot_{kind}.png'),-1)
                expected.append((kind,*composite(frame,sprite,x,y,scale)))
            found=self.detector.detect(frame)
            for kind,x,y in expected:
                hits=[h for h in found if h['kind']==kind and abs(h['x']-x)<12 and abs(h['y']-y)<12]
                self.assertTrue(hits,(scale,kind,found))
                self.assertIsNotNone(self.detector.verify(frame,hits[0]))

    def test_no_bonus_on_real_plants_suns_or_bag(self):
        for name in ('reference_board.png','test_active_board.png','test_sun_drops.png','test_reward.png'):
            self.assertEqual(self.detector.detect(cv2.imread(str(ROOT/'assets'/name))),[],name)

    def test_no_seed_bank_pickups_and_no_diamonds(self):
        frame=cv2.imread(str(ROOT/'assets/reference_board.png'))
        composite(frame,cv2.imread(str(ROOT/'assets/loot_chocolate.png'),-1),620,8,.8)
        self.assertEqual(self.detector.detect(frame),[])
        self.assertNotIn('diamond',KINDS)

    def test_two_fresh_observations_and_bounded_retries(self):
        m=LootManager(); p=dict(kind='present',x=620,y=160,score=.01)
        m.observe([p],10); self.assertIsNone(m.next(10))
        m.observe([p],10); self.assertIsNone(m.next(10))
        for stamp in (11,14,17):
            m.observe([p],stamp)
            self.assertIs(m.next(stamp),p)
            m.attempted(p,stamp)
            self.assertIsNone(m.next(stamp+.5))
        m.observe([p],20)
        with self.assertRaises(RuntimeError): m.next(20)

    def test_no_click_after_disappearance_or_stale_observation(self):
        m=LootManager(); p=dict(kind='chocolate',x=620,y=160,score=.01)
        m.observe([p],10);m.observe([p],11)
        self.assertIsNone(m.next(14))
        m.observe([],12);self.assertIsNone(m.next(12))

    def test_full_garden_notice_is_not_a_collectible_screen(self):
        v=Vision()
        result=[([[200,200],[600,200],[600,240],[200,240]],'Oh no! Your garden is too full!',.99),
                ([[360,380],[440,380],[440,420],[360,420]],'OK',.99)]
        v.ocr=Mock(return_value=(result,None))
        with patch.object(v.loot,'detect') as detect:
            obs=v.read(np.zeros((600,800,3),np.uint8))
        self.assertEqual(obs['state'],'garden_full'); self.assertEqual(obs['loot'],[])
        detect.assert_not_called()


class SlotTests(unittest.TestCase):
    def setUp(self):
        self.ref=cv2.imread(str(ROOT/'assets/reference_board.png'))
        self.frame=cv2.imread(str(ROOT/'assets/seed_catalogue.png'))
        self.manager=PlantingManager(yaml.safe_load((ROOT/'strategy/last_stand.yaml').read_text()),self.ref)

    def ten_slots(self):
        return cv2.imread(str(ROOT/'assets/test_seed_tray_ten.png'))

    def fill_nine(self,frame,count=9):
        for i in range(9):
            rx=90+52*i; sx=77+(52 if count==9 else 51)*i
            frame[13:57,sx+7:sx+42]=self.ref[13:57,rx+7:rx+42]

    def test_detect_recorded_nine_and_ten(self):
        self.assertEqual(self.manager.slot_count(self.frame),9)
        self.assertEqual(self.manager.slot_count(self.ten_slots()),10)

    def test_real_changed_zombie_lineup_does_not_change_capacity(self):
        frame=cv2.imread(str(ROOT/'assets/test_seed_tray_zombies.png'))
        self.assertEqual(self.manager.slot_count(frame),9)
        self.assertEqual(self.manager.selection(frame)[0],'select')

    def test_background_outside_tray_does_not_affect_capacity(self):
        for count,frame,edge in [(9,self.frame.copy(),558),(10,self.ten_slots(),599)]:
            frame[:87,edge:]=0
            self.assertEqual(self.manager.slot_count(frame),count)
            frame[:87,edge:]=255
            self.assertEqual(self.manager.slot_count(frame),count)

    def test_nine_complete_does_not_choose_filler(self):
        self.fill_nine(self.frame)
        self.assertEqual(self.manager.selection(self.frame),('done',None))

    def test_tenth_wallnut_required_then_done(self):
        frame=self.ten_slots(); self.fill_nine(frame,10)
        kind,point=self.manager.selection(frame)
        self.assertEqual(kind,'select'); self.assertTrue(185<point[0]<230 and 130<point[1]<180,point)
        sx=77+51*9
        frame[13:57,sx+7:sx+42]=self.manager.catalogue[134:178,188:223]
        self.assertEqual(self.manager.selection(frame),('done',None))
        self.manager.build()
        self.assertNotIn('wall_nut',[p for _,_,p in self.manager.queue])
        self.assertEqual(len(SEEDS),9)

    def test_every_selection_step_on_recorded_trays(self):
        for count,frame in ((9,self.frame.copy()),(10,self.ten_slots())):
            plants=SEEDS+(['wall_nut'] if count==10 else [])
            for i,plant in enumerate(plants):
                kind,point=self.manager.selection(frame)
                self.assertEqual(kind,'select',(count,i,kind))
                rx=90+52*i
                tpl=(self.manager.catalogue[134:178,188:223] if plant=='wall_nut'
                     else self.ref[13:57,rx+7:rx+42])
                x,y=point
                crop=frame[round(y-22):round(y+22),int(x-17.5):int(x+17.5)]
                self.assertGreater(float(cv2.matchTemplate(crop,tpl,cv2.TM_CCOEFF_NORMED).max()),.68)
                sx=77+(52 if count==9 else 51)*i
                frame[13:57,sx+7:sx+42]=tpl
            self.assertEqual(self.manager.selection(frame),('done',None))

    def test_extrapolated_ten_slot_width_is_rejected(self):
        frame=self.frame.copy()
        frame[:87,558:611]=self.frame[:87,505:558]
        frame[:87,538:591]=self.frame[:87,485:538]
        with self.assertRaises(RuntimeError): self.manager.slot_count(frame)

    def test_unknown_tray_fails_without_guessing(self):
        with self.assertRaises(RuntimeError): self.manager.slot_count(np.zeros_like(self.frame))


class BonusFlowTests(unittest.TestCase):
    def setUp(self):
        from bot import Bot
        self.bot=Bot.__new__(Bot)
        b=self.bot
        b.same=0; b.previous=None; b.reward_hits=[]; b.last_ui=0; b.ui_attempts={}
        b.setup=False; b.resume_setup=False; b.reward_pending=False; b.garden_full=False
        b.sun_pending=None; b.pending=None; b.sun_recent={}; b.dry=False
        b.loot=LootManager(); b.repairs=Mock(); b.repairs.next.return_value=None
        b.vision=Mock(); b.vision.overlay_blocks_board.return_value=False; b.vision.suns.return_value=[]
        b.controller=Mock(); b.click=Mock(); b.plant=Mock(); b.frame=object()
        b.stats=dict(loot_clicks=0,loot_by_kind={},garden_full_notices=0)
        self.item=dict(kind='present',x=620,y=160,score=.01)
        b.vision.loot.verify.return_value=self.item

    def observe(self,stamp,state='active',items=None,words=None):
        obs=dict(state=state,sun=500,_captured=stamp,loot=items or [],words=words or [])
        with patch('bot.time.monotonic',return_value=stamp): self.bot.tick(obs)

    def test_repair_precedes_bonus_collection(self):
        self.observe(100,items=[self.item])
        self.bot.repairs.next.return_value=(6,5,'pumpkin')
        self.observe(101,items=[self.item])
        self.bot.plant.assert_called_once_with(6,5,'pumpkin',fast=True)
        self.bot.vision.loot.verify.assert_not_called()
        self.bot.click.assert_not_called()

    def test_confirmed_target_cancels_seed_cursor_before_click(self):
        actions=Mock()
        actions.attach_mock(self.bot.controller.cancel,'cancel')
        actions.attach_mock(self.bot.click,'click')
        self.observe(100,items=[self.item]); self.observe(101,items=[self.item])
        self.assertEqual([c[0] for c in actions.mock_calls],['cancel','click'])
        self.bot.click.assert_called_once_with((620,160))
        self.assertEqual(self.bot.stats['loot_by_kind'],{'present':1})

    def test_stale_target_never_clicked(self):
        self.bot.vision.loot.verify.return_value=None
        self.observe(100,items=[self.item]); self.observe(101,items=[self.item])
        self.bot.click.assert_not_called()

    def test_full_garden_closes_only_recognized_ok_and_skips_plants(self):
        words=[dict(text='ok',x=400,y=400)]
        self.observe(100,'garden_full',words=words);self.observe(101,'garden_full',words=words)
        self.bot.click.assert_called_once_with((400,400))
        self.bot.click.reset_mock()
        self.observe(102,items=[self.item]);self.observe(103,items=[self.item])
        self.bot.click.assert_not_called()
        self.assertTrue(self.bot.garden_full)
