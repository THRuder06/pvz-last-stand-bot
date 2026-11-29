import sys
import unittest
from unittest.mock import patch
import launcher

class LauncherTests(unittest.TestCase):
    def test_double_click_enables_input_but_waits_for_f8(self):
        with patch.object(sys,'argv',['PvZ-Last-Stand-Bot.exe']),patch('bot.main') as main:
            launcher.run()
            main.assert_called_once()
            self.assertEqual(sys.argv,['PvZ-Last-Stand-Bot.exe','--execute'])

    def test_explicit_arguments_are_preserved(self):
        with patch.object(sys,'argv',['PvZ-Last-Stand-Bot.exe','--help']),patch('bot.main') as main:
            launcher.run()
            self.assertEqual(sys.argv,['PvZ-Last-Stand-Bot.exe','--help'])
            main.assert_called_once()

    def test_self_test_never_starts_automation(self):
        with patch.object(sys,'argv',['PvZ-Last-Stand-Bot.exe','--self-test']),patch('launcher.self_test') as check,patch('bot.main') as main:
            launcher.run();check.assert_called_once();main.assert_not_called()
