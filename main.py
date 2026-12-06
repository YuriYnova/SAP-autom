import os
import sys
from pathlib import Path

from studio.ui import main

if __name__ == '__main__':
    if getattr(sys, 'frozen', False):
        os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(Path(sys._MEIPASS) / 'browsers')
    main()
