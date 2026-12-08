import sys
from pathlib import Path

# admin_api(정책 판단·토큰 해시)를 같은 저장소의 admin-backend에서 가져온다
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'access-gate'))
sys.path.insert(0, str(ROOT / 'admin-backend'))
