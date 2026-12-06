# discord-photo-mailer

Discord 비공개 채널에서 선택한 사진을 원본 그대로 ZIP에 담아 이메일로 보내는 봇입니다.

## Discord에서 사진 보내기

1. 지정 채널에서 `/이메일 등록 주소:example@test.com`을 실행해 받을 주소를 등록합니다. 등록한 주소는 `/이메일 확인`으로 조회하고 `/이메일 변경 주소:new@example.com`으로 바꿉니다.
2. `/전송`을 실행하고 전송 창의 **보낼 사진**에서 사진을 선택해 제출합니다. 채널에 이미 올린 사진도 이 창에서 다시 선택해야 합니다.
3. 봇은 제출할 때마다 메일 한 통을 보내고, 명령을 실행한 사람에게만 결과를 보여줍니다.

기본 허용 형식은 JPEG, PNG, GIF, WebP, HEIC입니다. 한 번에 최대 10장, 사진 합계 15 MiB까지 보낼 수 있습니다. ZIP을 첨부해 인코딩한 메일에는 25 MiB 한도가 따로 적용됩니다. 용량이 넘으면 사진을 나눠 `/전송`을 다시 실행하세요.

봇은 SMTP 서버가 메일을 수락하면 발송 성공으로 기록하고, 같은 작업의 중복 발송을 막습니다. 수락 여부가 불확실하다는 응답을 받으면 다시 보내기 전에 편지함을 확인하세요.

## 설정

[.env.example](.env.example)을 복사해 만든 `.env`에 Discord 봇 토큰, 허용할 서버와 채널 ID, SMTP 호스트와 포트, 발신 주소(`MAIL_FROM`)를 입력합니다. Discord 서버에 봇을 설치하고, 대상 채널에서 봇을 쓸 사용자에게 **채널 보기**와 **애플리케이션 명령 사용** 권한을 부여합니다.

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
