import unittest
from vision.board_detector import Calibration, match_reference
import cv2
from pathlib import Path
import numpy as np
import yaml

ROOT=Path(__file__).resolve().parents[1]

class GeometryTests(unittest.TestCase):
    def setUp(self): self.cal=Calibration(800,600,[40,85,760,595],'test')
    def test_corners(self):
        self.assertEqual(self.cal.cell(1,1),(80,128))
        self.assertEqual(self.cal.cell(6,9),(720,552))
    def test_scaling(self):
        self.assertEqual(self.cal.cell(6,9,1600,1200),(1440,1105))
    def test_reject_invalid(self):
        for r,c in [(0,1),(7,1),(1,0),(1,10)]:
            with self.assertRaises(ValueError): self.cal.cell(r,c)
        with self.assertRaises(ValueError): self.cal.cell(1,1,1000,600)
        with self.assertRaises(ValueError): Calibration(800,600,[40,85,900,595],'test')
    def test_reference_vs_menu(self):
        ref=cv2.imdecode(np.fromfile(str(ROOT/'assets/reference_board.png'),dtype=np.uint8),1)
        menu=cv2.imdecode(np.fromfile(str(ROOT/'assets/reference_menu.png'),dtype=np.uint8),1)
        self.assertGreater(match_reference(ref,ref),.99)
        self.assertLess(match_reference(menu,ref),.55)
        dialog=cv2.imdecode(np.fromfile(str(ROOT/'assets/reference_continue.png'),dtype=np.uint8),1)
        self.assertLess(match_reference(dialog,ref),.55)
    def test_live_regression(self):
        ref=cv2.imdecode(np.fromfile(str(ROOT/'assets/reference_board.png'),dtype=np.uint8),1)
        frame=cv2.imdecode(np.fromfile(str(ROOT/'assets/test_active_board.png'),dtype=np.uint8),1)
        self.assertGreater(match_reference(frame,ref),.55)
        frame[:,440:]=0
        self.assertLess(match_reference(frame,ref),.55)
    def test_strategy_budget_and_layers(self):
        s=yaml.safe_load((ROOT/'strategy/last_stand.yaml').read_text(encoding='utf-8'))
        costs=s['costs']; total=0; occupied=set()
        for cell in s['cells']:
            pos=(cell['row'],cell['col']); self.assertNotIn(pos,occupied); occupied.add(pos)
            if cell['row'] in (3,4): self.assertEqual(cell['base'],'lily_pad')
            chain=s['planting_chains'][cell['plant']]
            total+=sum(costs[p] for p in chain)
            total+=costs.get(cell.get('base'),0)+costs.get(cell.get('protection'),0)
        self.assertEqual(total,4850)
        self.assertNotIn('coffee_bean',s['planting_chains']['gold_magnet'])

if __name__=='__main__': unittest.main()
