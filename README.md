# discord-photo-mailer

Discord 비공개 채널에 올라온 사진을 원본 그대로 ZIP으로 묶고, 사진을 올린 사용자가 등록한 주소로 보내는 Python 봇입니다. Oracle Cloud Infrastructure(OCI) VM에서는 Docker Compose로 실행합니다.

> A Discord bot that bundles photo attachments into a ZIP and emails it to a configured address.

## 처리 흐름

1. 지정된 사용자가 비공개 채널에 사진을 한 메시지로 올립니다.
2. 봇이 Discord Gateway의 `MESSAGE_CREATE` 이벤트를 받아 서버·채널·작성자 ID와 첨부파일을 확인합니다.
3. 작업을 한 건씩 처리합니다. 첨부파일을 작업별 임시 디렉터리에 내려받고, 원본 화질을 유지한 채 ZIP으로 묶습니다.
4. ZIP을 첨부한 메일을 생성하고, 인코딩을 포함한 최종 메일 크기가 설정 한도 안이면 SMTP로 발송합니다.
5. 봇이 원본 메시지에 발송 결과를 답장하고, 성공 여부와 관계없이 작업용 임시 파일을 삭제합니다.

메시지 하나가 발송 한 건입니다. 사진을 여러 메시지로 나누면 메시지마다 메일이 발송됩니다. 용량 한도를 넘으면 발송을 중단하고 사진을 나눠 올리라고 안내합니다. JPEG처럼 이미 압축된 사진은 ZIP으로 묶어도 용량이 크게 줄지 않습니다.

## 파일 구조

```text
discord-photo-mailer/
├── app/
│   ├── bot.py          # Discord 연결, 이벤트 수신, 순차 처리, 결과 답장
│   ├── config.py       # 환경 변수 로드와 설정 검증
│   ├── archive.py      # 사진 첨부 검증, 다운로드, ZIP 생성
│   ├── mailer.py       # 메일 생성, 크기 검사, SMTP 발송
│   └── jobs.py         # SQLite 발송 상태와 중복 처리 관리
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

- **Discord** — 봇 토큰과 허용 서버·채널·사용자 ID를 설정합니다. 앱에서 `Message Content Intent`를 켜고, 봇에는 해당 채널에서 메시지를 받고 답장하는 데 필요한 권한을 부여합니다. 사용자를 추가하려면 `DISCORD_ADDITIONAL_USER_IDS`에 Discord 사용자 ID를 쉼표로 구분해 입력합니다.
- **SMTP** — 발신·수신 주소, 호스트, 포트를 설정합니다. 기본 포트는 `587/TCP`이며 STARTTLS가 필요합니다. 공급자가 인증을 요구하면 사용자 이름과 비밀번호를 함께 설정합니다.
- **제한** — 기본값은 JPEG·PNG·GIF·WebP, 메시지당 최대 10장과 다운로드 합계 15 MiB, 인코딩된 최종 메일 25 MiB입니다. 확장자와 파일 시작 부분의 이미지 형식을 확인합니다. 실제 발송에는 발신·수신 메일 서버의 용량 제한과 첨부 형식 정책도 적용됩니다.
- **중복 방지** — Discord 메시지 ID를 SQLite의 고유 키로 사용합니다. 이미 발송한 작업은 건너뜁니다. 실패가 확인된 발송을 다시 시도하려면 사진을 새 메시지로 올립니다. SMTP 응답을 받기 전에 연결이 끊겼거나 발송 상태를 기록하기 전에 봇이 중단되면, 같은 메시지의 자동 재발송을 보류합니다. 새 메시지를 올리기 전에 수신 여부를 확인합니다. 발송 성공 답장은 SMTP 서버가 메일을 수락했다는 뜻입니다.

## Discord에서 수신 주소 등록

지정 채널에서 `/이메일 등록`을 고르고 `주소`에 이메일을 입력합니다. 예를 들어 `/이메일 등록 주소:example@test.com`을 실행합니다. 완료 응답은 명령을 실행한 본인에게만 표시됩니다. 같은 명령을 다시 실행하면 이후 사진을 보낼 주소를 바꿀 수 있습니다. SQLite에는 서버와 Discord 사용자별로 주소를 저장합니다.

`DISCORD_USER_ID`에 지정된 사용자는 주소를 등록하기 전까지 `MAIL_TO`로 받습니다. 추가 사용자는 각자 주소를 등록해야 사진을 보낼 수 있습니다. 모든 메일은 `MAIL_FROM`에 지정한 발신 계정으로 보냅니다.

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

`.env`에 봇 토큰과 서버·채널·사용자 ID를 설정합니다. Discord Developer Portal에서 **Message Content Intent**를 켜고, 봇에 대상 채널을 보고 메시지를 보내고 메시지 기록을 읽을 권한을 부여합니다.

**Gmail에서 보내는 경우** 아래 SMTP 값을 사용합니다. Google 계정의 2단계 인증을 켠 뒤 앱 비밀번호를 생성하고, 표시용 공백 없이 `SMTP_PASSWORD`에 입력합니다. `MAIL_TO`에는 같은 Gmail 주소나 본인이 받을 다른 이메일 주소를 넣을 수 있습니다. [Gmail SMTP 설정](https://developers.google.com/workspace/gmail/imap/imap-smtp) · [Google 앱 비밀번호](https://support.google.com/accounts/answer/185833)

```dotenv
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=you@gmail.com
SMTP_PASSWORD=replace-with-app-password
MAIL_FROM=you@gmail.com
MAIL_TO=you@gmail.com
```

다른 발신 공급자를 쓰면 해당 공급자의 STARTTLS 호스트·포트와 SMTP 인증 정보를 사용합니다. OCI는 2021년 6월 23일 이후에 생성된 테넌시의 인터넷 방향 TCP 25를 기본 차단합니다. VM의 네트워크에서 발신 SMTP 서버의 587번 포트로 나갈 수 있어야 합니다. 봇이 Discord에도 먼저 연결하므로 인바운드 포트를 공개할 필요는 없습니다. [OCI 아웃바운드 SMTP 제한](https://docs.oracle.com/en-us/iaas/releasenotes/changes/f7e95770-9844-43db-916c-6ccbaf2cfe24/index.htm)

컨테이너를 시작하고 로그를 봅니다. 로컬에 Docker가 있다면 같은 명령으로 미리 검증할 수 있습니다. 같은 토큰으로 동시에 실행 중인 봇이 있다면 기존 인스턴스를 먼저 중지합니다.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose logs -f bot
```

지정한 Discord 계정으로 지정 채널에 작은 JPG나 PNG 한 장을 올립니다. 봇의 SMTP 수락 답장과 본인 편지함의 `Discord 사진` 메일을 확인하고, `photos.zip`을 열어 봅니다. 메일이 보이지 않으면 스팸함도 확인합니다.

### 운영

SQLite는 `bot-state` named volume에 저장되므로 컨테이너를 재생성해도 발송 기록을 유지합니다. `docker compose down -v`는 이 기록을 삭제합니다. `.env`를 바꿨다면 아래 명령으로 컨테이너를 재생성합니다.

```sh
docker compose up -d --force-recreate
```

업무용 사진은 Discord 업로드, OCI VM 처리, 외부 SMTP 발송 경로에 대한 회사 허용 여부를 확인한 뒤 사용합니다.

