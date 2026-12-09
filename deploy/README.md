# 데모 서버 배포 (AWS Lightsail)

관리자 콘솔·관리자 API·로그 API·이상탐지기를 서버 한 대에 Docker Compose로 올린다.
외부에는 웹 서버(Caddy, 80/443)만 열리고 HTTPS는 자동 발급된다. 접속하면 첫 화면에서 **관리자/사용자**를 고른다.

```txt
브라우저 ──HTTPS──▶ web (Caddy :443)
                     ├─ /gate/*                     → access-gate (사용자 토큰으로 검사)
                     ├─ /api/admin/login·logout, /api/self/*
                     │                               → admin-api (로그인 없이 열림: 관리자 로그인, 사용자 등록·로그인)
                     ├─ 그 외 /api/*  ── admin-api가 관리자 로그인 쿠키 확인 (forward_auth) 후
                     │     ├─ /api/v1/*  → log-api :8000 → log-db
                     │     └─ /api/*     → admin-api :8001 → control-db
                     └─ 그 외          → 첫 화면·사용자 화면·관리자 콘솔 정적 파일 (공개, 데이터 없음)
                   log-detector (주기 실행) → log-db
```

> **관리자 로그인**: 첫 화면에서 「관리자」를 고르고 `.env`의 `BASIC_AUTH_USER`와 그 비밀번호를 입력한다. admin-api가 확인하고 12시간짜리 로그인 쿠키를 준다. 관리 API·로그 API는 이 쿠키가 있어야 Caddy를 통과한다. 계정은 팀·멘토에게만 공유하고 비밀번호는 길게 만든다.
> **사용자**: 사용자에게는 접속 주소만 알려 주면 된다. 첫 화면 「사용자 → 처음 등록」에서 사용자 ID·이름·부서·에이전트를 등록하고, 이후에는 같은 ID·이름·부서로 로그인해 본인 상태·토큰 상태·사용 방법을 본다. 등록한 사용자는 관리자가 「등록된 사용자」에서 **승인**하고 접근 정책을 정하기 전까지 모든 접근이 차단된다. 모르는 사용자는 삭제한다.
> 사용자 로그인(ID·이름·부서)은 비밀번호가 아니므로 본인 정보와 토큰 **상태**만 보여 준다. 토큰 값이나 등록 문자열은 이 화면에서 나오지 않는다.
> `ADMIN_SESSION_SECRET`(선택, 무작위 문자열)을 `.env`에 두면 admin-api를 재시작해도 로그인이 유지된다. 비우면 재시작할 때 다시 로그인한다.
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

# 관리자 로그인 계정 (첫 화면). 비밀번호는 해시로만 저장한다 (원래 비밀번호는 따로 안전하게 공유)
echo "BASIC_AUTH_USER=sentinel" >> .env
read -rsp "관리자 비밀번호: " PW; echo
echo "BASIC_AUTH_HASH='$(docker run --rm caddy:2.10.0-alpine caddy hash-password --plaintext "$PW")'" >> .env
unset PW

# 로그인 쿠키 서명 키 (선택)
echo "ADMIN_SESSION_SECRET=$(openssl rand -hex 32)" >> .env
```

`BASIC_AUTH_HASH`는 `$`가 들어 있으므로 **작은따옴표로 감싼 채로** 둔다 (위 명령이 그렇게 넣는다). `.env`는 Git에 올라가지 않는다.

## 5. 실행

```bash
docker compose -f compose.yaml -f deploy/compose.deploy.yaml up -d --build
docker compose -f compose.yaml -f deploy/compose.deploy.yaml ps
```

처음에는 이미지 빌드로 몇 분 걸린다. 모든 서비스가 `running`(DB·API는 `healthy`)이 되면 브라우저에서 `https://3-35-12-34.sslip.io` 로 접속해 첫 화면에서 「관리자」를 고르고 아이디·비밀번호를 입력한다.

처음 접속 전 데이터가 비어 있으므로 **에이전트 → 대상 서버**를 등록한다. 사용자가 첫 화면에서 스스로 등록하면 「등록된 사용자」에서 **승인**하고 **접근 정책**에서 권한을 부여한다.

## 6. 업데이트 (main에 새 코드가 병합된 뒤)

7단계 자동 배포를 설정했다면 병합만 하면 된다. 직접 갱신할 때는 서버에서:

```bash
~/agent-sentinel/deploy/update.sh
```

`update.sh`는 main을 받아(`git merge --ff-only`) 다시 빌드·실행하고, 모든 서비스가 `running`(DB·API는 `healthy`)이 될 때까지 기다린다. 서버에서 파일을 직접 고쳐 main과 갈라졌으면 멈추므로, 코드는 항상 PR로 바꾼다.

순서는 정해져 있다 (PR F):

1. DB 기동 → 2. 스키마 변경 (`admin-migrate`, `log-migrate`: 소유자 계정으로 alembic을 한 번 실행하고 끝난다) → 3. 서비스 계정 권한 (`control-db/migrate`, `log-db/migrate`, `business-db/migrate`: 멱등) → 4. 앱 기동 (각 서비스는 전용 계정으로 접속한다)

`docker compose ... up`을 직접 실행하면 3단계가 빠져 앱이 계정을 찾지 못하므로, 배포는 `update.sh`로만 한다.

서비스 계정 비밀번호(`.env`): `CONTROL_GATE_DB_PASSWORD`(게이트), `CONTROL_ADMIN_APP_DB_PASSWORD`(관리자 API), `LOG_API_DB_PASSWORD`(로그 API), `LOG_DETECTOR_DB_PASSWORD`(탐지기). 비우면 `POSTGRES_PASSWORD`를 쓴다. 서버에서는 값을 따로 정한다 (`.env.example` 참고).

DB 데이터는 Docker 볼륨(`log-data`, `control-data`)에 남는다. 스키마 변경은 `*-migrate` 서비스가 PR 설명에 적힌 대로 실행한다 (데이터가 바뀔 수 있으니 PR 설명을 확인한다).

로그 쓰기는 접근 게이트 `https://<접속 주소>/gate/logs`(사용자 토큰)로만 받는다. 관리자로 로그인해도 `POST /api/v1/logs`는 403이다 (조회 GET은 그대로).

## 7. 자동 배포 (GitHub Actions, 처음 한 번)

main에 병합되면 [`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml)이 배포용 SSH 키로 서버에 접속해 `deploy/update.sh`를 실행한다. 문서만 바뀐 병합(`docs/`, `*.md`)은 배포하지 않는다. 결과는 저장소 **Actions** 탭에서 보고, 같은 화면의 **Run workflow**로 수동 실행할 수도 있다.

배포용 키는 `authorized_keys`의 `command=`로 **`update.sh`만 실행하도록 제한**한다. 키가 새어도 서버 셸을 얻을 수 없다.

**서버에서** (Connect using SSH):

```bash
cd ~/agent-sentinel && git pull   # update.sh를 처음 받는다

# 배포 전용 키 만들기 (비밀번호 없음)
ssh-keygen -t ed25519 -N "" -C "github-actions-deploy" -f ~/deploy_key
echo "command=\"$HOME/agent-sentinel/deploy/update.sh\",restrict $(cat ~/deploy_key.pub)" >> ~/.ssh/authorized_keys

# GitHub Secret에 넣을 값 출력
cat ~/deploy_key                                                                 # → DEPLOY_SSH_KEY
echo "$(curl -s https://checkip.amazonaws.com) $(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"   # → DEPLOY_KNOWN_HOSTS
```

**GitHub에서** 저장소 → **Settings → Secrets and variables → Actions → New repository secret**:

| 이름 | 값 |
|---|---|
| `DEPLOY_HOST` | 고정 IP (예: `3.35.12.34`) |
| `DEPLOY_USER` | `ubuntu` |
| `DEPLOY_SSH_KEY` | `cat ~/deploy_key` 출력 전체 (`-----BEGIN`부터 `-----END ... KEY-----`까지) |
| `DEPLOY_KNOWN_HOSTS` | 위 `echo` 출력 한 줄 (`IP ssh-ed25519 AAAA...`) |

등록한 뒤 **서버에서 개인 키를 지운다**: `rm ~/deploy_key ~/deploy_key.pub`. Actions 탭 → **Deploy demo server → Run workflow**로 한 번 실행해 확인한다.

- 배포가 실패해도(빌드 오류 등) 이전 컨테이너가 계속 떠 있는 경우가 많다. Actions 로그를 확인한다.
- 키를 폐기하려면 `~/.ssh/authorized_keys`에서 `github-actions-deploy` 줄을 지운다.

## 운영 메모

| 할 일 | 명령 |
|---|---|
| 로그 보기 | `docker compose -f compose.yaml -f deploy/compose.deploy.yaml logs -f web admin-api` |
| 멈추기 (데이터 유지) | `docker compose -f compose.yaml -f deploy/compose.deploy.yaml stop` |
| 관리자 비밀번호 변경 | `.env`에서 `BASIC_AUTH_HASH` 줄을 지우고 4단계 방식으로 다시 넣은 뒤 `docker compose -f compose.yaml -f deploy/compose.deploy.yaml up -d admin-api` |
| 관리 DB 백업 | `docker compose exec control-db pg_dump -U sentinel_admin control_db > control_backup.sql` |

- `docker compose down -v`는 **DB 데이터를 지운다.** 데모 데이터를 초기화할 때만 쓴다.
- HTTPS가 안 되면: Lightsail 방화벽에 80·443이 열려 있는지, `SITE_ADDRESS`의 IP가 고정 IP와 같은지, `logs web`에 인증서 오류가 있는지 확인한다.
- DB·API 포트(5432, 8000, 8001)는 서버 내부(127.0.0.1)에만 열려 있어 외부에서 직접 접근할 수 없다.
