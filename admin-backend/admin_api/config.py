from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, make_url


class Settings(BaseSettings):
    """환경변수는 ADMIN_ 접두어를 쓴다 (예: ADMIN_DB_HOST). 로그 서비스 설정과 섞이지 않게 분리."""
    model_config = SettingsConfigDict(env_prefix='ADMIN_', env_file='.env', extra='ignore')

    # 지정하면 아래 개별 값 대신 사용 (예: 로컬 실험용 sqlite:///./control.db)
    database_url: SecretStr | None = None
    db_host: str = 'localhost'
    db_port: int = 5434
    db_name: str = 'control_db'
    db_user: str = 'sentinel_admin'
    db_password: SecretStr = SecretStr('')
    # 관리자 FE(Vite 개발 서버) 주소
    cors_origins: list[str] = ['http://localhost:5173', 'http://127.0.0.1:5173']
    # 사용자 PC가 접속하는 접근 게이트 주소 (예: https://<접속 주소>/gate). 등록 문자열에 넣는다.
    gate_public_url: str = ''
    # 업무 DB 읽기 전용 계정 주소 (sentinel_biz_ro). 정책 화면의 테이블 목록에만 쓴다. 없으면 직접 입력 방식으로 바뀐다.
    business_db_url: SecretStr | None = None
    # DDL(구조 변경) 판정을 켤지. 꺼져 있으면 DDL은 DDL_DISABLED로 차단한다 (DDL 전용 연결은 아직 없다).
    policy_allow_ddl: bool = False
    # 관리자 콘솔 로그인 (첫 화면의 아이디·비밀번호). 비밀번호는 bcrypt 해시 (caddy hash-password 결과를 그대로 쓴다).
    # 둘 다 비어 있으면 로컬 개발 모드: 로그인 없이 'local' 관리자로 본다. 데모 서버에서는 반드시 채운다.
    console_user: str = ''
    console_password_hash: SecretStr = SecretStr('')
    # 로그인 쿠키 서명 키. 비우면 시작할 때마다 새로 만든다 (재시작하면 다시 로그인).
    session_secret: SecretStr = SecretStr('')
    session_hours: int = 12

    @property
    def console_login_enabled(self) -> bool:
        return bool(self.console_user and self.console_password_hash.get_secret_value())

    @property
    def sqlalchemy_url(self) -> URL:
        if self.database_url is not None:
            return make_url(self.database_url.get_secret_value())
        return URL.create('postgresql+psycopg', username=self.db_user,
                          password=self.db_password.get_secret_value(),
                          host=self.db_host, port=self.db_port, database=self.db_name)


@lru_cache
def get_settings() -> Settings:
    return Settings()
