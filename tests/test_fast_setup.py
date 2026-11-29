import unittest
from unittest.mock import Mock, patch
from bot import Bot

class ContinuousSetupTests(unittest.TestCase):
    def setUp(self):
        b=self.b=Bot.__new__(Bot)
        b.setup=True;b.dry=False;b.setup_pending=None;b.setup_last_action=0
        b.expected_sun=325;b.selection_attempts=0;b.frame=None
        b.strategy={'costs':{'lily_pad':25,'garlic':50}}
        b.planting=Mock()
        b.planting.queue=[(3,i,'lily_pad') for i in range(1,6)]+[(3,1,'garlic')]
        b.vision=Mock();b.plant=Mock();b.controller=Mock();b.stats={'setups_completed':0}
        self.clock=100
        timer=patch('bot.time.monotonic',side_effect=lambda:self.clock);timer.start()
        writer=patch('bot.write_json');writer.start()
        self.addCleanup(timer.stop);self.addCleanup(writer.stop)

    def audit(self,sun):
        self.clock+=1
        self.b.advance_setup({'sun':sun,'_captured':self.clock})

    def test_entire_plan_sent_without_intermediate_checks(self):
        b=self.b;expected=list(b.planting.queue);b.advance_setup()
        self.assertEqual([c.args for c in b.plant.call_args_list],expected)
        self.assertTrue(all(c.kwargs=={'fast':True} for c in b.plant.call_args_list))
        b.vision.ready.assert_not_called()
        b.advance_setup();self.assertEqual(b.plant.call_count,6)
        self.audit(150);self.assertFalse(b.setup)
        self.assertEqual(b.stats['setups_completed'],1)

    def test_stale_observation_does_not_finish(self):
        b=self.b;b.advance_setup();b.advance_setup({'sun':150,'_captured':100})
        self.assertTrue(b.setup);self.assertIsNotNone(b.setup_pending)

    def test_missed_click_never_causes_blind_replay(self):
        b=self.b;b.advance_setup();self.audit(175)
        self.assertEqual(b.plant.call_count,6);self.assertTrue(b.setup)
        self.clock+=9
        with self.assertRaisesRegex(RuntimeError,'no automatic replay'):self.audit(175)
        self.assertEqual(b.plant.call_count,6)

    def test_unknown_sun_waits(self):
        b=self.b;b.advance_setup();self.audit(None)
        self.assertEqual(b.plant.call_count,6);self.assertTrue(b.setup)

    def test_interrupted_prefix_is_audited_before_continuing(self):
        b=self.b;b.plant.side_effect=[None,InterruptedError('F8')]
        with self.assertRaises(InterruptedError):b.advance_setup()
        self.assertEqual(len(b.setup_pending['items']),2)
        b.plant.side_effect=None
        self.audit(275)
        self.assertEqual([c.args[1] for c in b.plant.call_args_list],[1,2,3,4,5,1])
        self.audit(150);self.assertFalse(b.setup)

    def test_ambiguous_pause_does_not_continue(self):
        b=self.b;b.plant.side_effect=[None,InterruptedError('F8')]
        with self.assertRaises(InterruptedError):b.advance_setup()
        b.plant.side_effect=None;self.audit(300)
        self.assertEqual(b.plant.call_count,2)

    def test_burst_clears_leftover_cursor(self):
        b=self.b;actions=Mock()
        actions.attach_mock(b.controller.cancel,'cancel');actions.attach_mock(b.plant,'plant')
        b.advance_setup();self.assertEqual(actions.mock_calls[0][0],'cancel')
        b.controller.cancel.assert_called_once_with(fast=True)

    def test_real_plan_keeps_all_dependencies_before_upgrades(self):
        from gameplay.planting_manager import PlantingManager
        from pathlib import Path
        import yaml
        root=Path(__file__).resolve().parents[1]
        strategy=yaml.safe_load((root/'strategy/last_stand.yaml').read_text())
        manager=PlantingManager(strategy,None);manager.build()
        queue=manager.queue
        self.assertEqual(sum(strategy['costs'][p] for _,_,p in queue),4850)
        for cell in strategy['cells']:
            row,col=cell['row'],cell['col']
            chain=strategy['planting_chains'].get(cell['plant'],[cell['plant']])
            if cell['base']:chain=[cell['base']]+chain
            positions=[queue.index((row,col,p)) for p in chain]
            self.assertEqual(positions,sorted(positions))
