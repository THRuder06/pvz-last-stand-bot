import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import cv2
import yaml
from vision.game_vision import Vision
from gameplay.repair_manager import RepairManager,TARGETS
from gameplay.planting_manager import PlantingManager
from core.controller import Controller
from core.single_instance import SingleInstance

ROOT=Path(__file__).resolve().parents[1]

class AutomationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.vision=Vision()
    def image(self,name):
        return cv2.resize(cv2.imread(str(ROOT/'assets'/name)),(800,600))
    def test_real_target_presence_and_absence(self):
        full=self.image('reference_board.png'); empty=self.image('test_empty_targets.png')
        for target in TARGETS:
            self.assertEqual(self.vision.cell_status(full,*target),'present',target)
            self.assertEqual(self.vision.cell_status(empty,*target),'absent',target)
    def test_missing_pumpkin_preserves_inner_marigold(self):
        frame=self.image('reference_board.png')
        # Real unprotected Marigold from the same row replaces only the test cell image.
        for r in (1,6):
            y=128+85*(r-1)
            frame[y-40:min(600,y+40),360:440]=frame[y-40:min(600,y+40),40:120]
            self.assertEqual(self.vision.cell_status(frame,r,5,'pumpkin'),'absent')
    def test_no_suns_on_plants_coins_or_reward(self):
        for name in ['reference_board.png','test_active_board.png','test_reward.png']:
            self.assertEqual(self.vision.suns(self.image(name)),[])
    def test_real_sun_drop(self):
        hits=self.vision.suns(self.image('test_sun_drops.png'))
        self.assertTrue(any(abs(x-613)<20 and abs(y-192)<20 for x,y in hits),hits)
    def test_repair_needs_four_frames_and_budget(self):
        v=Mock(); v.cell_status.return_value='absent'; v.ready.return_value=True
        v.severe_pumpkin.return_value=False;v.threat_near.return_value=False
        r=RepairManager()
        for _ in range(3): self.assertIsNone(r.next(None,v,500))
        self.assertEqual(r.next(None,v,500),TARGETS[0])
        self.assertIsNone(r.next(None,v,25))
        v.cell_status.return_value='unknown'
        self.assertIsNone(r.next(None,v,500))
        self.assertTrue(all(n==0 for n in r.missing.values()))
    def test_occluded_garlic_probe_is_bounded(self):
        v=Mock();v.cell_status.return_value='unknown';v.ready.return_value=True
        v.severe_pumpkin.return_value=False;v.threat_near.return_value=False
        r=RepairManager()
        for _ in range(2): self.assertIsNone(r.next(None,v,500))
        task=r.next(None,v,500);self.assertEqual(task[2],'garlic')
        for key in TARGETS:
            r.probes[key]=3
        self.assertIsNone(r.next(None,v,500))
    def test_complete_initial_plan(self):
        strategy=yaml.safe_load((ROOT/'strategy/last_stand.yaml').read_text())
        p=PlantingManager(strategy,self.vision.ref);p.build()
        self.assertEqual(sum(strategy['costs'][q[2]] for q in p.queue),4850)
        self.assertEqual(sum(q[2]=='coffee_bean' for q in p.queue),6)
        for r,c,plant in p.queue:
            if plant=='coffee_bean': self.assertIn((r,c,'gloom_shroom'),p.queue)
    def test_window_focus_prevents_input(self):
        m=Mock(); m.current.return_value.foreground=False
        c=Controller(m,False)
        with patch('core.controller.pg.click') as click:
            with self.assertRaises(InterruptedError): c.click(100,100)
            click.assert_not_called()
    def test_second_instance_rejected(self):
        lock=SingleInstance('Local\\PvZLastStandImageBotTest')
        try:
            with self.assertRaises(RuntimeError): SingleInstance('Local\\PvZLastStandImageBotTest')
        finally: lock.close()
    def test_preventive_pumpkin_reserves_two_garlic(self):
        v=Mock();v.cell_status.return_value='present';v.ready.return_value=True
        v.severe_pumpkin.return_value=True;v.threat_near.return_value=True
        r=RepairManager()
        with patch('gameplay.repair_manager.time.monotonic',side_effect=[100,101,102,103]):
            self.assertIsNone(r.next(None,v,224))
            self.assertIsNone(r.next(None,v,224))
            self.assertEqual(r.next(None,v,225)[2],'pumpkin')
            v.severe_pumpkin.return_value=False
            self.assertIsNone(r.next(None,v,500))
    def test_last_pumpkin_damage_stage_from_real_frame(self):
        frame=self.image('test_pumpkin_states.png')
        self.assertTrue(self.vision.severe_pumpkin(frame,6,4))
        self.assertFalse(self.vision.severe_pumpkin(frame,6,5))
    def test_reward_and_dialog_ocr(self):
        self.assertEqual(self.vision.read(self.image('test_reward.png'))['state'],'reward')
        self.assertEqual(self.vision.read(self.image('reference_menu.png'))['state'],'mini_games')

    def test_real_2300_counter_is_not_rotated(self):
        self.assertEqual(self.vision.read(self.image('test_sun_2300.png'),False)['sun'],2300)

    def test_menu_after_reward_has_no_bag(self):
        frame=self.image('test_reward_already_collected.png')
        self.assertIsNone(self.vision.reward_point(frame))
        self.assertEqual(self.vision.read(frame,False)['state'],'mini_games')

    def test_fast_setup_requires_visible_preparation_button(self):
        self.assertTrue(self.vision.preparation_visible(self.image('test_sun_2300.png')))
        self.assertFalse(self.vision.preparation_visible(self.image('test_active_board.png')))

    def test_preparation_reads_real_budget_with_crop_only(self):
        obs=self.vision.read_preparation(self.image('test_sun_2300.png'))
        self.assertEqual(obs['state'],'intermission')
        self.assertEqual(obs['sun'],2300)

    def test_preparation_falls_back_when_board_is_active(self):
        with patch.object(self.vision,'read',return_value={'state':'active'}) as read:
            result=self.vision.read_preparation(self.image('test_active_board.png'))
        self.assertEqual(result['state'],'active');read.assert_called_once()

if __name__=='__main__': unittest.main()
