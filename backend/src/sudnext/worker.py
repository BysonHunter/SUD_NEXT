"""One analysis per process; no mutable ML or plotting state shared between jobs."""
import os
import sys
import traceback
from .config import DATA


if __name__ == '__main__':
    os.environ.setdefault('YOLO_CONFIG_DIR',str(DATA/'runtime/yolo'))
    os.environ.setdefault('MPLCONFIGDIR',str(DATA/'runtime/matplotlib'))
    os.environ.setdefault('MPLBACKEND','Agg')
    from .pipeline import run,SeriesChoiceRequired
    from .storage import study_dir,write_json
    identity = sys.argv[1]
    try: run(identity)
    except SeriesChoiceRequired:
        sys.exit(3)
    except Exception:
        traceback.print_exc()
        write_json(study_dir(identity)/'failure.json',dict(message='Обработка не завершена. Подробности в журнале задания.'))
        sys.exit(1)
