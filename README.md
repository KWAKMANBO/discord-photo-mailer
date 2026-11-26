# discord-photo-mailer

Discord 비공개 채널에 올라온 사진을 원본 그대로 ZIP으로 묶고, 정해진 이메일 주소로 보내는 Python 봇입니다. Oracle Cloud Infrastructure(OCI) VM 한 대에서 `systemd` 서비스로 실행합니다.

> A Discord bot that bundles photo attachments into a ZIP and emails it to a configured address.

## 처리 흐름

1. 지정된 사용자가 비공개 채널에 사진을 한 메시지로 올립니다.
2. 봇이 Discord Gateway의 `MESSAGE_CREATE` 이벤트를 받아 서버·채널·작성자 ID와 첨부파일을 확인합니다.
3. 작업을 한 건씩 처리합니다. 첨부파일을 작업별 임시 디렉터리에 내려받고, 원본 화질을 유지한 채 ZIP으로 묶습니다.
4. ZIP을 첨부한 메일을 생성하고, 인코딩을 포함한 최종 메일 크기가 설정 한도 안이면 SMTP로 발송합니다.
5. 봇이 원본 메시지에 발송 결과를 답장하고, 성공 여부와 관계없이 작업용 임시 파일을 삭제합니다.

메시지 하나가 발송 한 건입니다. 사진을 여러 메시지로 나누면 메시지마다 메일이 발송됩니다. 용량 한도를 넘으면 발송을 중단하고 사진을 나눠 올리라고 안내합니다. JPEG처럼 이미 압축된 사진은 ZIP으로 묶어도 용량이 크게 줄지 않습니다.

## 예정된 파일 구조

```text
discord-photo-mailer/
├── app/
│   ├── bot.py          # Discord 연결, 이벤트 수신, 순차 처리, 결과 답장
│   ├── config.py       # 환경 변수 로드와 설정 검증
│   ├── archive.py      # 사진 첨부 검증, 다운로드, ZIP 생성
│   ├── mailer.py       # 메일 생성, 크기 검사, SMTP 발송
│   └── jobs.py         # SQLite 발송 상태와 중복 처리 관리
├── deploy/
│   └── autosendimage.service  # systemd 유닛
├── .env.example        # 설정 이름과 예시 값
├── .gitignore
├── requirements.txt   # discord.py
└── README.md
```

Discord 연동에는 `discord.py`를 사용합니다. ZIP, 메일, 발송 상태 저장은 Python 표준 라이브러리 `zipfile`, `email`, `smtplib`, `sqlite3`로 처리합니다. SMTP 같은 블로킹 작업은 Discord 이벤트 루프 밖에서 실행합니다.

## 설정과 발송 상태

- **Discord** — 봇 토큰과 허용 서버·채널·사용자 ID를 설정합니다. 앱에서 `Message Content Intent`를 켜고, 봇에는 해당 채널에서 메시지를 받고 답장하는 데 필요한 권한을 부여합니다.
- **SMTP** — 발신·수신 주소, 호스트, 포트, 인증 정보를 설정합니다. 기존 SMTP 공급자가 지원하는 경우 `587/TCP`에서 STARTTLS를 사용합니다.
- **제한** — 허용 이미지 형식, 첨부 개수·다운로드 용량 상한, 최종 메일 크기 상한을 둡니다. 메일 상한은 발신·수신 측 제한과 ZIP 허용 여부를 확인한 뒤 정합니다.
- **중복 방지** — Discord 메시지 ID를 SQLite의 고유 키로 사용합니다. 이미 발송한 작업은 건너뜁니다. SMTP 서버가 메일을 받았는지 불확실한 경우 자동 재발송을 보류하고 확인이 필요하다고 알립니다. 발송 성공 답장은 SMTP 서버가 메일을 수락했다는 뜻입니다.

## VM 배포와 확인

1. OCI 홈 리전의 Always Free VM에 Python과 프로젝트를 설치합니다. 봇은 VM에서 Discord로 접속하므로 공개 웹훅 주소 없이 운영할 수 있습니다.
2. 실제 토큰과 SMTP 인증 정보는 Git에 올리지 않고, VM의 접근 권한을 제한한 환경 변수 파일에서 서비스에 주입합니다. SQLite는 재부팅 후에도 유지되는 경로에 둡니다.
3. `systemd`로 부팅 시 자동 시작과 장애 시 재시작을 설정합니다. OCI Always Free VM은 장기간 사용량이 낮으면 회수될 수 있습니다.
4. 외부 공유가 허용된 사진을 여러 장 올려 ZIP 수신, 원본 파일 확인, Discord 결과 답장까지 검증합니다. 용량 초과와 동일 메시지 재처리도 확인합니다.

업무용 사진은 Discord 업로드, OCI VM 처리, 외부 SMTP 발송 경로에 대한 회사 허용 여부를 확인한 뒤 사용합니다.

