# discord-photo-mailer

Discord 비공개 채널에서 선택한 사진을 ZIP에 담아 이메일로 보내는 봇입니다.

## Discord에서 사진 보내기

1. 지정 채널에서 `/이메일 등록 주소:example@test.com`을 실행해 받을 주소를 등록합니다. 등록한 주소는 `/이메일 확인`으로 조회하고 `/이메일 변경 주소:new@example.com`으로 바꿉니다.
2. 휴대폰에서는 지정 채널의 **+** 버튼으로 사진을 여러 장 골라 올립니다. 봇이 확인 버튼을 달아 답장하면 사진을 올린 사람이 **메일로 보내기** 또는 **취소**를 누릅니다. 확인 버튼은 5분 후 만료됩니다. 봇은 지원 형식의 첨부 사진을 긴 변 기준 최대 2,048px로 줄이고 ZIP 하나에 담아 메일 한 통을 보냅니다. 일반 사진은 JPEG로, 투명 이미지와 애니메이션은 WebP로 저장합니다. 발송 결과는 버튼을 누른 사람에게만 보입니다.
3. 원본 파일이 필요하면 `/전송` 창에서 사진을 제출합니다. 발송 결과는 명령을 실행한 사람에게만 표시됩니다.

기본 허용 형식은 JPEG, PNG, GIF, WebP, HEIC입니다. 한 번에 최대 10장까지 처리합니다. 봇의 다운로드 상한은 채팅의 **메일로 보내기**에서 합계 100 MiB(`MAX_RESIZE_DOWNLOAD_BYTES`), `/전송`에서 합계 15 MiB(`MAX_DOWNLOAD_BYTES`)입니다. ZIP을 첨부해 인코딩한 메일에는 기본 25 MiB 한도가 적용됩니다. 용량이 넘으면 사진을 나눠 보내세요.

봇은 SMTP 서버가 메일을 수락하면 발송 성공으로 기록하고, 같은 작업의 중복 발송을 막습니다. 수락 여부가 불확실하다는 응답을 받으면 다시 보내기 전에 편지함을 확인하세요.

## 설정

[.env.example](.env.example)을 복사해 만든 `.env`에 Discord 봇 토큰, 허용할 서버와 채널 ID, SMTP 호스트와 포트, 발신 주소(`MAIL_FROM`)를 입력합니다. Discord 서버에 봇을 설치하고, 대상 채널에서 봇을 쓸 사용자에게 **채널 보기**와 **애플리케이션 명령 사용** 권한을 부여합니다.

봇을 시작하기 전에 Discord Developer Portal의 **Bot → Privileged Gateway Intents**에서 **Message Content Intent**를 켭니다. 봇에게 대상 채널의 **채널 보기**, **메시지 기록 보기**, **메시지 보내기** 권한을 부여합니다. `/전송`의 ZIP은 Discord에서 내려받은 파일을 그대로 담습니다. 휴대폰 앱이 업로드 전에 사진을 압축하면 Discord에 올라간 파일에 그 압축이 반영됩니다.

SMTP 기본 포트는 587이며 서버가 STARTTLS를 지원해야 합니다. 인증이 필요하면 `SMTP_USERNAME`과 `SMTP_PASSWORD`를 함께 설정합니다. Gmail을 쓴다면 2단계 인증을 켜고 발급한 앱 비밀번호를 공백 없이 입력하세요. [Gmail SMTP 설정](https://developers.google.com/workspace/gmail/imap/imap-smtp) · [Google 앱 비밀번호](https://support.google.com/accounts/answer/185833)

```dotenv
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=you@gmail.com
SMTP_PASSWORD=replace-with-app-password
MAIL_FROM=you@gmail.com
```

## Docker로 실행하기

Docker와 Docker Compose가 필요합니다. 저장소 루트에서 `.env`를 처음 만들 때 아래 명령을 실행하고 설정값을 채웁니다. `JOBS_DB_PATH`는 주석 상태로 두세요.

```sh
cp -n .env.example .env
chmod 600 .env
```

컨테이너에서 Discord와 SMTP 서버에 연결할 수 있어야 합니다. 인바운드 포트는 열 필요가 없습니다. 같은 토큰으로 실행 중인 봇이 있다면 먼저 중지한 뒤 컨테이너를 시작합니다.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose logs --timestamps -f bot
```

처음 띄운 뒤에는 지정 채널에서 작은 JPG나 PNG를 한 장 보내 보세요. 편지함에서 `Discord 사진` 메일을 찾아 `photos.zip`이 열리는지 확인합니다.

SQLite는 `bot-state` 볼륨에 서버·사용자별 수신 주소와 발송 기록을 저장합니다. 컨테이너를 재생성해도 데이터는 남습니다. `docker compose down -v`를 실행하면 볼륨과 함께 데이터가 삭제됩니다. `.env`를 수정했다면 컨테이너를 재생성합니다.

```sh
docker compose up -d --force-recreate
```

다운로드 문제를 확인할 때는 컨테이너 로그를 보세요. 봇은 Discord가 알려준 첨부 크기와 실제 다운로드한 크기가 다르면 로그에 남깁니다. 다운로드가 끝났는지는 HTTP 응답의 `Content-Length`나 마지막 청크로 확인합니다.

## Docker Hub 이미지로 OCI에 배포하기

1. Docker Hub에 `discord-photo-mailer` 저장소를 만들고, 이미지를 올릴 계정의 **Read & Write** 액세스 토큰을 발급합니다.
2. GitHub 저장소의 **Settings → Secrets and variables → Actions**에서 `DOCKERHUB_USERNAME`을 저장소 변수로, `DOCKERHUB_TOKEN`을 저장소 시크릿으로 등록합니다.
3. `main`에 푸시하면 GitHub Actions가 Compose 설정과 이미지에서 봇 모듈을 불러올 수 있는지 확인한 뒤, 검증한 이미지를 전체 커밋 SHA를 태그로 붙여 발행합니다. PR에서는 검증만 실행됩니다.

OCI VM의 기존 프로젝트 디렉터리에 `compose.yaml`과 `compose.deploy.yaml`을 두고, `.env`의 `BOT_IMAGE`를 실제 Docker Hub 계정명과 발행된 태그로 설정합니다. 비공개 이미지라면 먼저 `sudo docker login --username DOCKER_ID`를 실행하고 읽기 권한 토큰으로 로그인합니다.

```sh
sudo docker compose -f compose.yaml -f compose.deploy.yaml pull bot
sudo docker compose -f compose.yaml -f compose.deploy.yaml up -d bot
sudo docker compose -f compose.yaml -f compose.deploy.yaml logs --tail=50 bot
```

이전에 이 VM에서 Compose로 실행했다면 같은 디렉터리와 Compose 프로젝트 이름을 사용해야 기존 `bot-state` 볼륨을 다시 연결합니다. 이전 버전으로 돌아가려면 `BOT_IMAGE`에 이전 커밋 SHA 태그를 지정하고 같은 명령을 실행합니다.
