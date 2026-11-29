@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Проверено: Plants vs. Zombies GOTY 1.2.0.1096, английский интерфейс.
echo Нужны: оконный режим 800x600, открытый Last Stand, 9 или 10 слотов.
echo Покупки: Gloom-shroom, Gold Magnet и Wall-nut First Aid.
echo PvZ Bot: после загрузки нажмите F8 в окне игры.
echo F8 — старт / пауза бота. F9 — выход.
echo Начать новое прохождение проще из Mini-Games или выбора растений.
echo Для текущей волны нужна согласованная расстановка и тот же порядок семян.
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" bot.py --execute --position-window %*
) else (
  echo Run install.cmd first.
)
pause
