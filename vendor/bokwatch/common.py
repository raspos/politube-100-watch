"""Compatibility paths for unchanged upstream press.py / press_verify.py."""
from pathlib import Path
import json
import datetime as dt
import yaml
DATA = Path(__file__).resolve().parents[2] / 'data'
KST = dt.timezone(dt.timedelta(hours=9))
def now_kst():
    return dt.datetime.now(KST)
def read_json(path, default=None):
    return json.loads(Path(path).read_text(encoding='utf-8')) if Path(path).exists() else default
def load_yaml(name):
    return yaml.safe_load((DATA / name).read_text(encoding='utf-8'))
