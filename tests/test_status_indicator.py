import unittest
from unittest.mock import Mock, patch
from core.status_indicator import StatusIndicator, panel_position, stage_text


class StatusTests(unittest.TestCase):
    def test_panel_does_not_cover_game(self):
        work = (0,0,1920,1040)
        for game in [(100,100,916,738),(0,0,800,600),(1120,440,1920,1040)]:
            x,y = panel_position(work,game)
            l,t,r,b = game
            self.assertTrue(x+460<=l or x>=r or y+78<=t or y>=b)
            self.assertTrue(0<=x<=1920-460 and 0<=y<=1040-78)

    def test_hide_instead_of_covering_fullscreen_game(self):
        self.assertIsNone(panel_position((0,0,800,600),(0,0,800,600)))

    def test_secondary_monitor(self):
        x,y = panel_position((-1920,0,0,1080),(-1800,100,-980,740))
        self.assertTrue(-1920<=x<=-460 and 0<=y<=1002)

    def test_sound_only_on_state_transition(self):
        with patch('core.status_indicator.threading.Thread.start'):
            s = StatusIndicator()
        s.update('paused'); s.update('paused'); s.update('running'); s.update('running')
        self.assertEqual(s._sounds.qsize(),2)
        self.assertEqual(s._sounds.get_nowait(),'paused')
        self.assertEqual(s._sounds.get_nowait(),'running')

    def test_muted_notifications(self):
        with patch('core.status_indicator.threading.Thread.start'):
            s = StatusIndicator(sound=False)
        s.update('error')
        self.assertTrue(s._sounds.empty())

    def test_stage_distinguishes_planting_and_combat(self):
        self.assertIn('Выбирает',stage_text({'state':'seed_selection'}))
        self.assertIn('7',stage_text({'state':'intermission'},True,7))
        self.assertIn('защитой',stage_text({'state':'active'}))

    def test_f8_enables_waiting_without_clicking_unfocused_game(self):
        import bot as app
        fake = Mock()
        fake.stats = {'completed':0,'setups_completed':0}
        fake.manager.current.return_value.foreground = False
        keys = Mock()
        # First loop paused, second F8 enables waiting, third F9 exits.
        keys.pressed.side_effect = [False,False,False,True,True]
        with patch.object(app,'Bot',return_value=fake), \
             patch.object(app,'Hotkeys',return_value=keys), \
             patch.object(app,'StatusIndicator') as indicator, \
             patch.object(app,'SingleInstance'), \
             patch.object(app,'ThreadPoolExecutor'), \
             patch.object(app,'write_json'), \
             patch.object(app.logging,'basicConfig'), \
             patch.object(app.logging,'FileHandler'), \
             patch.object(app,'dpi_awareness'), \
             patch.object(app.time,'sleep'), \
             patch('sys.argv',['bot.py']):
            app.main()
        modes = [c.args[0] for c in indicator.return_value.update.call_args_list]
        self.assertEqual(modes,['paused','waiting','stopped'])
        fake.capture.grab.assert_not_called()
        fake.tick.assert_not_called()
        indicator.return_value.close.assert_called_once()
