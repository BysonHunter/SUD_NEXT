"""All process configuration is explicit and belongs to this project."""
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[3]
DATA = Path(os.environ.get('SUDNEXT_DATA', str(ROOT / 'data'))).resolve()
MODEL = Path(os.environ.get('SUDNEXT_MODEL', str(ROOT / 'models/kidney_yolo26.pt'))).resolve()
VERSION = '0.1.0'
DEVICE = os.environ.get('SUDNEXT_DEVICE', 'cpu')
UPLOAD_LIMIT = 2 * 1024**3
CHUNK_UPLOAD_LIMIT = int(os.environ.get('SUDNEXT_CHUNK_UPLOAD_LIMIT', str(8 * 1024**3)))
