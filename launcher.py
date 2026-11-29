"""Portable EXE entry point. Normal launch waits for F8 before input."""
import sys
import traceback

def self_test():
    import cv2
    import yaml
    from bot import RESOURCE_ROOT, ROOT
    from vision.game_vision import Vision
    from gameplay.planting_manager import PlantingManager
    from vision.screen_capture import ScreenCapture
    vision=Vision()
    strategy=yaml.safe_load((RESOURCE_ROOT/'strategy/last_stand.yaml').read_text(encoding='utf-8'))
    planting=PlantingManager(strategy,vision.ref)
    assert planting.slot_count(planting.catalogue)==9
    planting.build()
    assert sum(strategy['costs'][p] for _,_,p in planting.queue)==4850
    frame=cv2.imread(str(RESOURCE_ROOT/'assets/test_sun_2300.png'))
    assert vision.read_preparation(frame)['sun']==2300
    assert vision.read(vision.menu,False)['state']=='mini_games'
    capture=ScreenCapture();capture.close()
    print('SELF-TEST OK: OCR, models, assets, strategy, capture initialization')
    print('Logs directory:',ROOT/'logs')

def run():
    if '--self-test' in sys.argv:
        self_test();return
    from bot import main
    # Source bot.py retains its dry-run default. Double-clicking the EXE enables
    # input but still starts paused; no automatic window movement or game launch.
    if len(sys.argv)==1:sys.argv.append('--execute')
    main()

if __name__=='__main__':
    try:run()
    except Exception:
        traceback.print_exc()
        if len(sys.argv)<=2 and sys.stdin.isatty():input('Press Enter to close...')
        sys.exit(1)
