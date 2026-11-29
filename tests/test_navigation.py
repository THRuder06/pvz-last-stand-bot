import unittest
from unittest.mock import Mock, patch
from vision.game_vision import Vision, menu_state
from bot import Bot
from gameplay.loot_manager import LootManager
import numpy as np


def word(text,x,y): return dict(text=text,x=x,y=y)


class NavigationTests(unittest.TestCase):
    def test_main_menu_button_is_not_minigames_list(self):
        words=[word('Adventure',550,150),word('Mini-Games',550,240),
               word('Puzzle',550,320),word('Survival',550,400)]
        self.assertEqual(menu_state(words),'main_menu')
        self.assertEqual(Vision.button(None,dict(words=words),'mini games'),(550,240))

    def test_main_menu_survives_missing_adventure_ocr(self):
        self.assertEqual(menu_state([word('Mini Games',550,240),word('Survival',550,400)]),'main_menu')

    def test_stale_reward_on_menu_does_not_exhaust_retry_limit(self):
        b=self.make_bot();b.same=2;b.previous='reward';b.ui_attempts={'reward':3}
        b.reward_pending=True;b.last_ui=80;b.vision.reward_point.return_value=None
        with patch('bot.time.monotonic',return_value=100):
            b.tick(dict(state='reward',words=[word('reward',403,207)],sun=None,loot=[]))
        b.click.assert_not_called()

    def test_reward_waits_for_collection_animation(self):
        b=self.make_bot();b.same=2;b.previous='reward';b.reward_pending=True;b.last_ui=96
        with patch('bot.time.monotonic',return_value=100):
            b.tick(dict(state='reward',words=[],sun=None,loot=[]))
        b.click.assert_not_called();b.vision.reward_point.assert_not_called()

    def test_list_requires_header_position(self):
        self.assertEqual(menu_state([word('Mini-Games',400,45),word('Last Stand',90,542)]),'mini_games')
        self.assertIsNone(menu_state([word('Mini-Games',550,240)]))

    def make_bot(self):
        b=Bot.__new__(Bot)
        b.same=0; b.previous=None; b.ui_attempts={}; b.last_ui=0; b.reward_hits=[]
        b.setup=False; b.resume_setup=False; b.reward_pending=False; b.garden_full=False
        b.pending=None; b.sun_pending=None; b.loot=LootManager(); b.repairs=Mock()
        b.dry=True; b.frame=None; b.stats={}; b.selection_attempts=0
        b.selection_submitted=None
        b.planting=Mock(); b.planting.selection.return_value=('select',(43.5,288));b.planting.capacity=9
        b.vision=Mock(); b.vision.button.side_effect=lambda obs,phrase: Vision.button(None,obs,phrase)
        b.click=Mock()
        return b

    def run_screens(self,states):
        b=self.make_bot(); stamp=100
        for state in states:
            words={'main_menu':[word('Mini-Games',550,240)],
                   'mini_games':[word('Last Stand',90,542)]}.get(state,[])
            obs=dict(state=state,words=words,sun=None,loot=[])
            # Menus must be stable twice; seed selection acts immediately.
            for _ in range(1 if state=='seed_selection' else 2):
                with patch('bot.time.monotonic',return_value=stamp): b.tick(obs)
                stamp+=3
        return b

    def test_without_save_goes_directly_to_seed_selection(self):
        b=self.run_screens(['main_menu','mini_games','seed_selection'])
        self.assertEqual([c.args[0] for c in b.click.call_args_list],[(550,240),(90,542),(43.5,288)])
        self.assertTrue(b.setup)

    def test_with_save_clicks_each_new_game_dialog_only_when_seen(self):
        b=self.run_screens(['main_menu','mini_games','continue_dialog','new_confirm','seed_selection'])
        self.assertEqual([c.args[0] for c in b.click.call_args_list],
                         [(550,240),(90,542),(506,372),(305,395),(43.5,288)])

    def test_confirmation_may_be_absent(self):
        b=self.run_screens(['mini_games','continue_dialog','seed_selection'])
        self.assertEqual([c.args[0] for c in b.click.call_args_list],[(90,542),(506,372),(43.5,288)])

    def test_after_lets_rock_waits_instead_of_rechecking_slots(self):
        b=self.make_bot(); b.dry=False
        b.planting.selection.return_value=('done',None)
        obs=dict(state='seed_selection',words=[word("Let's Rock!",230,560)],sun=5000,loot=[])
        with patch('bot.time.monotonic',return_value=100): b.tick(obs)
        with patch('bot.time.monotonic',return_value=103): b.tick(obs)
        b.click.assert_called_once_with((230,560))
        b.planting.selection.assert_called_once()
        self.assertEqual(b.selection_submitted,100)

    def test_confirmed_plant_immediately_advances_to_next(self):
        b=self.make_bot();b.dry=False;b.setup=True;b.expected_sun=1000
        b.frame=np.full((600,800,3),5,np.uint8)
        b.setup_pending=(3,1,'lily_pad',1000,99,np.zeros((75,70,3),np.uint8))
        b.planting.started=True;b.planting.queue=[(3,1,'lily_pad'),(3,2,'lily_pad')]
        b.strategy={'costs':{'lily_pad':25}};b.plant=Mock()
        obs=dict(state='intermission',words=[],sun=975,loot=[])
        with patch('bot.time.monotonic',return_value=100),patch('bot.write_json'):
            b.tick(obs)
        b.plant.assert_called_once_with(3,2,'lily_pad')
        self.assertEqual(b.expected_sun,975)
        self.assertEqual(b.setup_pending[:4],(3,2,'lily_pad',975))

    def test_unconfirmed_plant_still_waits(self):
        b=self.make_bot();b.dry=False;b.setup=True;b.expected_sun=1000
        b.frame=np.zeros((600,800,3),np.uint8)
        b.setup_pending=(3,1,'lily_pad',1000,99,np.zeros((75,70,3),np.uint8))
        b.planting.started=True;b.planting.queue=[(3,1,'lily_pad'),(3,2,'lily_pad')]
        b.strategy={'costs':{'lily_pad':25}};b.plant=Mock()
        with patch('bot.time.monotonic',return_value=100):
            b.tick(dict(state='intermission',words=[],sun=1000,loot=[]))
        b.plant.assert_not_called()
        self.assertEqual(len(b.planting.queue),2)

    def test_final_budget_blocks_incomplete_layout(self):
        for sun in (150,200):
            b=self.make_bot();b.dry=False;b.setup=True;b.setup_pending=None;b.setup_last_action=99
            b.planting.started=True;b.planting.queue=[];b.stats={'setups_completed':0}
            obs=dict(state='intermission',words=[],sun=sun,loot=[],_captured=100)
            with patch('bot.time.monotonic',return_value=100):
                if sun==150:
                    b.tick(obs);self.assertFalse(b.setup);self.assertEqual(b.stats['setups_completed'],1)
                else:
                    with self.assertRaisesRegex(RuntimeError,'Final setup budget mismatch'):b.tick(obs)
            b.click.assert_not_called()
