# discord-photo-mailer

Discord 비공개 채널에서 `/전송`을 실행하고 보낼 사진을 고르면, 선택한 사진을 원본 그대로 ZIP으로 묶어 등록된 주소로 보내는 Python 봇입니다. Oracle Cloud Infrastructure(OCI) VM에서는 Docker Compose로 실행합니다.

> A Discord bot that bundles photo attachments into a ZIP and emails it to a configured address.

## 처리 흐름

1. 지정된 비공개 채널에서 명령을 사용할 권한이 있는 사용자가 `/전송`을 실행합니다.
2. 열린 전송 창의 **보낼 사진**에서 사진을 한 장 이상 선택하고 제출합니다. 선택은 전송 창마다 따로 관리됩니다.
3. 봇은 서버·채널 ID와 사용자의 채널 권한을 확인하고, 사용자 ID로 등록 주소를 조회합니다. 이 전송 창에 첨부한 파일만 임시 디렉터리에 내려받아 원본 그대로 ZIP으로 묶습니다.
4. ZIP을 첨부한 메일을 생성하고, 인코딩을 포함한 최종 메일 크기가 설정 한도 안이면 SMTP로 발송합니다.
5. 봇은 전송을 실행한 사용자에게 발송 결과를 보여주고 작업용 임시 파일을 정리합니다.

전송 창 한 번 제출이 메일 한 통입니다. 채널에 올려둔 사진은 전송 창에서 직접 다시 선택해야 합니다. 용량 한도를 넘으면 사진을 나누어 선택하고 `/전송`을 다시 실행합니다.

## 파일 구조

```text
discord-photo-mailer/
├── app/
│   ├── bot.py          # Discord 연결, 전송 창, 순차 처리, 결과 응답
│   ├── config.py       # 환경 변수 로드와 설정 검증
│   ├── archive.py      # 사진 첨부 검증, 다운로드, ZIP 생성
│   ├── mailer.py       # 메일 생성, 크기 검사, SMTP 발송
│   └── jobs.py         # SQLite 수신 주소와 발송 상태 관리
├── deploy/
│   └── autosendimage.service  # 호스트에서 직접 실행할 때 쓰는 systemd 유닛
├── Dockerfile          # 봇 컨테이너 이미지
├── compose.yaml        # 봇 서비스와 SQLite 볼륨
├── .dockerignore
├── .env.example        # 설정 이름과 예시 값
├── .gitignore
├── requirements.txt   # discord.py
└── README.md
```

Discord 연동에는 `discord.py`를 사용합니다. ZIP, 메일, 발송 상태 저장은 Python 표준 라이브러리 `zipfile`, `email`, `smtplib`, `sqlite3`로 처리합니다. SMTP 같은 블로킹 작업은 Discord 이벤트 루프 밖에서 실행합니다.

## 설정과 발송 상태

- **Discord** — 봇 토큰과 허용 서버·채널 ID를 설정합니다. 지정 채널에서 **채널 보기**와 **애플리케이션 명령 사용** 권한이 있는 사용자는 이메일을 등록하고 사진을 전송할 수 있습니다. 기존 `.env`의 `DISCORD_ACCESS_MODE`, `DISCORD_USER_ID`, `DISCORD_ADDITIONAL_USER_IDS`는 삭제해도 됩니다.
- **SMTP** — 발신 주소, 호스트, 포트를 환경 변수로 설정합니다. 기본 포트는 `587/TCP`이며 STARTTLS가 필요합니다. 공급자가 인증을 요구하면 사용자 이름과 비밀번호를 함께 설정합니다.
- **제한** — 기본값은 JPEG·PNG·GIF·WebP·HEIC, 전송당 최대 10장과 다운로드 합계 15 MiB, 인코딩된 최종 메일 25 MiB입니다. 확장자와 파일 시작 부분의 이미지 형식을 확인합니다. 기존 `.env`에서 `ALLOWED_IMAGE_FORMATS`를 직접 지정했다면 HEIC를 허용할 때 목록에 `heic`를 추가합니다. 실제 발송에는 발신·수신 메일 서버의 용량 제한과 첨부 형식 정책도 적용됩니다.
- **중복 방지** — 전송 창을 연 Discord 명령의 상호작용 ID를 SQLite의 고유 키로 사용합니다. 이미 발송한 작업은 건너뜁니다. 실패가 확인된 발송을 다시 시도하려면 `/전송`을 새로 실행합니다. SMTP 수락 여부가 불확실하면 수신 여부를 먼저 확인합니다. 발송 성공 응답은 SMTP 서버가 메일을 수락했다는 뜻입니다.

## Discord에서 수신 주소 관리

지정 채널에서 처음에는 `/이메일 등록 주소:example@test.com`을 실행합니다. 이미 등록했다면 기존 주소를 유지하고 변경 명령을 안내합니다. 현재 주소는 `/이메일 확인`으로 볼 수 있고, 바꾸려면 `/이메일 변경 주소:new@example.com`을 실행합니다. 등록이나 변경에 올바르지 않은 주소를 입력하면 다시 입력하라고 안내합니다. 응답은 명령을 실행한 본인에게만 표시됩니다. SQLite에는 서버와 Discord 사용자별로 주소를 저장합니다.

모든 사용자는 사진을 보내기 전에 각자 수신 주소를 등록해야 합니다. 아직 등록하지 않은 사용자가 전송 창을 제출하면 봇이 등록 명령을 안내합니다. 수신 주소는 SQLite에서 읽고, 발신 주소는 환경 변수 `MAIL_FROM`을 사용합니다.

## 로컬 실행

Python 3.10 이상이 필요합니다. 저장소 루트에서 가상 환경을 만들고 의존성을 설치합니다.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

`.env`에 실제 값을 넣고 셸에서 환경 변수로 내보낸 뒤 봇을 실행합니다. 셸에서 특수 의미가 있는 값은 작은따옴표 등으로 인용합니다.

```sh
set -a
. ./.env
set +a
.venv/bin/python -m app.bot
```

## Docker로 실행하기

Docker Engine과 Compose 플러그인이 설치된 OCI VM에 프로젝트를 복사합니다. 저장소 루트에서 `.env`를 처음 만들 때 아래 명령을 실행하고 실제 값을 입력합니다. Docker를 사용할 때는 `JOBS_DB_PATH`를 주석 상태로 두면 됩니다.

```sh
cp -n .env.example .env
chmod 600 .env
```

### 내 이메일로 시험 발송

`.env`에 봇 토큰과 서버·채널 ID를 설정합니다. Discord 서버에 봇을 설치하고, 대상 채널에서 허용할 사용자에게 **채널 보기**와 **애플리케이션 명령 사용** 권한을 부여합니다.

**Gmail에서 보내는 경우** 아래 SMTP 값을 사용합니다. Google 계정의 2단계 인증을 켠 뒤 앱 비밀번호를 생성하고, 표시용 공백 없이 `SMTP_PASSWORD`에 입력합니다. [Gmail SMTP 설정](https://developers.google.com/workspace/gmail/imap/imap-smtp) · [Google 앱 비밀번호](https://support.google.com/accounts/answer/185833)

```dotenv
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=you@gmail.com
SMTP_PASSWORD=replace-with-app-password
MAIL_FROM=you@gmail.com
```

다른 발신 공급자를 쓰면 해당 공급자의 STARTTLS 호스트·포트와 SMTP 인증 정보를 사용합니다. OCI는 2021년 6월 23일 이후에 생성된 테넌시의 인터넷 방향 TCP 25를 기본 차단합니다. VM의 네트워크에서 발신 SMTP 서버의 587번 포트로 나갈 수 있어야 합니다. 봇이 Discord에도 먼저 연결하므로 인바운드 포트를 공개할 필요는 없습니다. [OCI 아웃바운드 SMTP 제한](https://docs.oracle.com/en-us/iaas/releasenotes/changes/f7e95770-9844-43db-916c-6ccbaf2cfe24/index.htm)

컨테이너를 시작하고 로그를 봅니다. 로컬에 Docker가 있다면 같은 명령으로 미리 검증할 수 있습니다. 같은 토큰으로 동시에 실행 중인 봇이 있다면 기존 인스턴스를 먼저 중지합니다.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose logs --timestamps -f bot
```

채널 권한이 있는 Discord 계정으로 지정 채널에서 `/이메일 등록`을 실행해 본인 수신 주소를 등록합니다. `/전송`을 실행하고 열린 창에서 작은 JPG나 PNG를 선택해 제출합니다. SMTP 수락 응답과 본인 편지함의 `Discord 사진` 메일을 확인하고, `photos.zip`을 열어 봅니다.

### 운영

로그에는 작업 ID, 첨부 개수, ZIP 준비 시작, SMTP 전송 시작 시 메일 크기와 발송 결과가 표시됩니다. 사진 준비 실패 시 지원하지 않는 형식, 확장자와 실제 형식 불일치, 첨부 개수·용량 초과, 다운로드 오류를 구분해 표시합니다. SMTP 단계에 걸린 시간도 확인할 수 있습니다. Discord에서는 실패한 단계가 전송한 사람에게 표시됩니다.

SQLite는 `bot-state` named volume에 저장되므로 컨테이너를 재생성해도 수신 주소와 발송 기록을 유지합니다. `docker compose down -v`는 이 데이터를 삭제합니다. `.env`를 바꿨다면 아래 명령으로 컨테이너를 재생성합니다.

```sh
docker compose up -d --force-recreate
```

업무용 사진은 Discord 업로드, OCI VM 처리, 외부 SMTP 발송 경로에 대한 회사 허용 여부를 확인한 뒤 사용합니다.

