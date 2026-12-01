# 데모 서버 배포 (AWS Lightsail)

관리자 콘솔·관리자 API·로그 API·이상탐지기를 서버 한 대에 Docker Compose로 올린다.
외부에는 웹 서버(Caddy, 80/443)만 열리고, HTTPS는 자동 발급, 모든 경로는 아이디·비밀번호로 막는다.

```txt
브라우저 ──HTTPS + 아이디·비밀번호──▶ web (Caddy :443)
                                       ├─ /api/v1/*  → log-api :8000 → log-db
                                       ├─ /api/*     → admin-api :8001 → control-db
                                       └─ 그 외      → 관리자 콘솔 정적 파일
                                     log-detector (주기 실행) → log-db
```

> **앱 자체 로그인(T-03)이 아직 없다.** 웹 서버의 아이디·비밀번호가 유일한 보호 수단이므로 계정은 팀·멘토에게만 공유하고, 비밀번호는 길게 만든다.
> MCP Gateway는 이 서버에 올리지 않는다. Gateway는 각자 PC에서 실행하며, 이 데모 서버의 정책 확인 API와는 연결하지 않는다 (Gateway는 인증 정보가 든 URL을 거부하고, Gateway↔API 인증은 T-03 범위).

## 1. 서버 만들기 (Lightsail 콘솔, 처음 한 번)

1. https://lightsail.aws.amazon.com → **Create instance**
2. 리전: **Seoul (ap-northeast-2)**, 플랫폼 **Linux/Unix**, 블루프린트 **OS Only → Ubuntu 24.04 LTS**
3. 요금제: **2 GB RAM 이상** (PostgreSQL 2개 + Python 서비스 3개 + 화면 빌드). 1 GB는 빌드 중 메모리가 부족할 수 있다. 가격은 콘솔에 표시된 값을 확인한다.
4. 인스턴스 이름(예: `agent-sentinel-demo`) → **Create instance**
5. 인스턴스 → **Networking** 탭
   - **Create static IP**로 고정 IP를 붙인다 (재시작해도 주소가 바뀌지 않게)
   - **IPv4 Firewall**에 **HTTPS(443)** 추가. SSH(22)·HTTP(80)는 기본으로 열려 있다 (80은 인증서 발급과 HTTPS 이동에 필요)

> Lightsail은 인스턴스를 **중지해도 요금이 나간다.** 데모가 끝나면 인스턴스와 고정 IP를 **삭제**해야 과금이 멈춘다.

## 2. 접속 주소 정하기

도메인 없이 [sslip.io](https://sslip.io)를 쓴다. 고정 IP가 `3.35.12.34`이면 주소는 **`3-35-12-34.sslip.io`** 다 (점을 `-`로 바꾸고 `.sslip.io`를 붙임). 별도 등록 없이 그 IP로 연결되고, Caddy가 이 이름으로 HTTPS 인증서를 받는다.

## 3. 서버 준비 (SSH, 처음 한 번)

Lightsail 인스턴스 화면의 **Connect using SSH**(브라우저 터미널)에서 실행한다.

```bash
# Docker 설치 (공식 설치 스크립트)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
exit   # 그룹 적용을 위해 창을 닫고 다시 Connect using SSH
```

```bash
git clone https://github.com/djm06294/agent-sentinel.git
cd agent-sentinel
```

## 4. 설정 파일(.env) 만들기

```bash
cp .env.example .env

# DB 비밀번호 (무작위)
sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" .env

# 접속 주소 (2단계에서 만든 주소로 바꾼다)
echo "SITE_ADDRESS=3-35-12-34.sslip.io" >> .env

# 웹 로그인 계정. 비밀번호는 해시로만 저장한다 (원래 비밀번호는 따로 안전하게 공유)
echo "BASIC_AUTH_USER=sentinel" >> .env
read -rsp "웹 비밀번호: " PW; echo
echo "BASIC_AUTH_HASH='$(docker run --rm caddy:2.10.0-alpine caddy hash-password --plaintext "$PW")'" >> .env
unset PW
```

`BASIC_AUTH_HASH`는 `$`가 들어 있으므로 **작은따옴표로 감싼 채로** 둔다 (위 명령이 그렇게 넣는다). `.env`는 Git에 올라가지 않는다.

## 5. 실행

```bash
docker compose -f compose.yaml -f deploy/compose.deploy.yaml up -d --build
docker compose -f compose.yaml -f deploy/compose.deploy.yaml ps
```

처음에는 이미지 빌드로 몇 분 걸린다. 모든 서비스가 `running`(DB·API는 `healthy`)이 되면 브라우저에서 `https://3-35-12-34.sslip.io` 로 접속해 아이디·비밀번호를 입력한다.

처음 접속 전 데이터가 비어 있으므로 **에이전트 → 사용자 → 대상 서버 → 접근 정책** 순서로 등록한다.

## 6. 업데이트 (main에 새 코드가 병합된 뒤)

```bash
cd agent-sentinel
git pull
docker compose -f compose.yaml -f deploy/compose.deploy.yaml up -d --build
```

DB 데이터는 Docker 볼륨(`log-data`, `control-data`)에 남는다. 마이그레이션은 API가 시작할 때 자동으로 적용된다 (마이그레이션에 따라 데이터가 바뀔 수 있으니 PR 설명을 확인한다).

## 운영 메모

| 할 일 | 명령 |
|---|---|
| 로그 보기 | `docker compose -f compose.yaml -f deploy/compose.deploy.yaml logs -f web admin-api` |
| 멈추기 (데이터 유지) | `docker compose -f compose.yaml -f deploy/compose.deploy.yaml stop` |
| 웹 비밀번호 변경 | `.env`의 `BASIC_AUTH_HASH`를 4단계 방식으로 바꾼 뒤 5단계 실행 |
| 관리 DB 백업 | `docker compose exec control-db pg_dump -U sentinel_admin control_db > control_backup.sql` |

- `docker compose down -v`는 **DB 데이터를 지운다.** 데모 데이터를 초기화할 때만 쓴다.
- HTTPS가 안 되면: Lightsail 방화벽에 80·443이 열려 있는지, `SITE_ADDRESS`의 IP가 고정 IP와 같은지, `logs web`에 인증서 오류가 있는지 확인한다.
- DB·API 포트(5432, 8000, 8001)는 서버 내부(127.0.0.1)에만 열려 있어 외부에서 직접 접근할 수 없다.
