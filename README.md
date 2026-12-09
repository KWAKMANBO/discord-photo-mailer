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

### OCI Run Command로 자동 배포하기

CD는 이미지가 발행되면 OCI API로 **Run Command**를 보내고 VM의 실행 결과를 기다립니다. VM은 배포 커밋의 Compose 파일을 GitHub에서 받고, 인스턴스의 IAM 권한으로 Vault에서 `.env`의 현재 버전을 읽습니다. Compose 검증과 이미지 다운로드에 성공하면 기존 프로젝트 경로에서 봇을 갱신합니다. [OCI Run Command 안내](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/runningcommands.htm)

**OCI에서 할 설정**

1. VM의 **Oracle Cloud Agent**에서 **Compute Instance Run Command** 플러그인이 실행 중인지 확인합니다.
2. 배포 전용 IAM 사용자와 그룹을 만들고, 그 사용자의 **API signing key**를 발급합니다. 그룹에는 배포 대상 컴파트먼트의 `use instance-agent-commands`만 부여합니다. 봇 VM만 포함하는 동적 그룹에는 같은 컴파트먼트의 `use instance-agent-command-execution-family`를 `where request.instance.id=target.instance.id` 조건으로 부여합니다. Run Command는 컴파트먼트의 VM에 명령을 전달할 수 있으므로 배포 전용 컴파트먼트를 권장합니다. [OCI Run Command 정책](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/instances.htm#run-command) · [OCI 권한 목록](https://docs.oracle.com/en-us/iaas/Content/Identity/Reference/corepolicyreference.htm)
3. VM과 같은 리전에서 **Identity & Security → Vault**로 들어가 `photo-mailer` 컴파트먼트에 기본 Vault와 **AES** 암호화 키를 만듭니다. 기존 Vault와 AES 키가 있으면 재사용합니다. [Vault 생성](https://docs.oracle.com/en-us/iaas/Content/KeyManagement/Tasks/managingvaults_topic-To_create_a_new_vault.htm)
4. **Identity & Security → Secret Management → Create secret**에서 `discord-photo-mailer-env`를 만듭니다. 위 Vault와 AES 키를 고르고 **Manual secret generation → Plain text**로 실제 `.env` 전체를 저장합니다. Secret 상세 화면에서 `ocid1.vaultsecret...`으로 시작하는 **Secret OCID**를 복사합니다. [Secret 생성](https://docs.oracle.com/en-us/iaas/Content/secret-management/Tasks/create-secret.htm)
5. **Identity & Security → Policies**에서 기존 Run Command 정책에 아래 문장을 추가합니다. `DiscordPhotoMailerVM`은 기존 AMD VM 동적 그룹 이름이고 `photo-mailer`는 시크릿이 속한 컴파트먼트 이름입니다. 플레이스홀더는 실제 Secret OCID로 바꿉니다. GitHub 저장소가 비공개라면 그 저장소에 **Contents: Read-only** 권한을 가진 GitHub Fine-grained PAT를 별도 Vault Secret에 저장하고, 그 OCID에도 같은 방식으로 읽기 권한을 한 줄 추가합니다. [Vault 읽기 권한](https://docs.oracle.com/en-us/iaas/Content/Identity/policyreference/keypolicyreference.htm) · [GitHub Contents API 권한](https://docs.github.com/en/rest/repos/contents#get-repository-content)

```text
Allow dynamic-group DiscordPhotoMailerVM to read secret-bundles in compartment photo-mailer where target.secret.id = 'ENV_SECRET_OCID'
```

**VM에서 한 번 할 설정**

기존 프로젝트 디렉터리에서 아래 명령을 실행합니다. Docker Hub 이미지가 비공개라면 위와 같이 VM의 root Docker 클라이언트에 읽기 권한으로 로그인합니다. 기존 `deploy.conf`가 두 줄이면 아래 방식으로 늘립니다. 첫 줄에는 현재 프로젝트의 절대 경로가 들어갑니다. GitHub 저장소가 비공개일 때는 다섯 번째 줄에 **GitHub 읽기 토큰의 Vault Secret OCID**를 추가합니다.

```sh
sudo apt-get update
sudo apt-get install -y ca-certificates curl jq python3-venv
sudo python3 -m venv /opt/discord-photo-mailer-oci-cli
sudo /opt/discord-photo-mailer-oci-cli/bin/pip install 'oci-cli==3.97.1'
sudo install -o root -g root -m 0755 deploy/deploy-discord-photo-mailer.sh /usr/local/sbin/deploy-discord-photo-mailer
sudo install -d -o root -g root -m 0755 /etc/discord-photo-mailer
printf '%s\n' "$(pwd -P)" 'your-docker-id' 'KWAKMANBO/discord-photo-mailer' 'ENV_SECRET_OCID' \
  | sudo tee /etc/discord-photo-mailer/deploy.conf >/dev/null
sudo chmod 0600 /etc/discord-photo-mailer/deploy.conf
sudo visudo -f /etc/sudoers.d/discord-photo-mailer-deploy
```

명령에서 `your-docker-id`와 `ENV_SECRET_OCID`를 실제 값으로 바꿉니다. `visudo`에는 아래 한 줄을 넣습니다. 이미 등록했다면 그대로 사용합니다.

```sudoers
ocarun ALL=(root) NOPASSWD: /usr/local/sbin/deploy-discord-photo-mailer
```

**GitHub Actions 설정**

- **Repository variables**에 `OCI_REGION`, `OCI_TENANCY_OCID`, `OCI_USER_OCID`, `OCI_API_FINGERPRINT`, `OCI_COMPARTMENT_OCID`, `OCI_INSTANCE_OCID`를 등록합니다. `OCI_INSTANCE_OCID`는 VM과 권한 설정을 마친 뒤 마지막에 등록하면 됩니다.
- **Repository secret** `OCI_API_KEY`에 배포 사용자의 암호 없는 API 서명용 PEM 개인키 전체를 등록합니다. VM은 Vault에 접근할 때 별도 API 키 없이 **Instance Principal**로 인증합니다. [OCI CLI 인증 변수](https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/clienvironmentvariables.htm) · [Instance Principal](https://docs.oracle.com/en-us/iaas/Content/Identity/Tasks/callingservicesfrominstances.htm)

다음 `main` 푸시부터 CD가 실행됩니다. `.env`만 바꿀 때는 OCI 콘솔에서 Secret의 새 버전을 **Current**로 지정하고, GitHub **Actions → OCI deployment → Run workflow**에서 `main`을 실행합니다. 이때 `main` 커밋의 이미지가 Docker Hub에 이미 발행되어 있어야 합니다. Actions에 표시된 명령 ID로 **Compute → Instances → Run command**에서 VM 실행 결과를 확인할 수 있습니다.

GitHub나 Vault에서 파일을 받지 못하거나, Compose 검증 또는 이미지 다운로드에 실패하면 기존 파일과 컨테이너를 유지합니다. 정상적으로 적용된 `.env`는 VM에서 root 소유, 권한 `600`으로 저장됩니다. 기존 `bot-state` 볼륨을 사용하려면 같은 프로젝트 폴더와 Compose 프로젝트 이름을 유지합니다.
