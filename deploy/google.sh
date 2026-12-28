#!/usr/bin/env bash
# Google Cloud에 올리거나 새 코드로 바꾼다: bash deploy/google.sh 프로젝트이름
# 가벼운 서버와 무거운 서버로 나눠 올린다. 이미 있는 것은 그대로 쓰므로 다시 실행해도 티켓은 남는다.
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS2_ARG_CONV_EXCL="--add-volume;--set-;--role;--args" CLOUDSDK_CORE_DISABLE_PROMPTS=1   # 윈도우의 Git Bash가 /data를 윈도우 경로로 바꾸지 않게 한다
P="$1" R=us-central1   # 무료 사용량이 있는 곳
g() { gcloud --project="$P" "$@"; }
have() { g "$@" >/dev/null 2>&1; }
B="$P-ticket" REPO="$R-docker.pkg.dev/$P/ticket" NOW=$(date +%m%d-%H%M%S)
WEB="ticket-web@$P.iam.gserviceaccount.com" JOB="ticket-job@$P.iam.gserviceaccount.com" MAKE="ticket-build@$P.iam.gserviceaccount.com"

echo "1. 필요한 기능 켜기"
g services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com firestore.googleapis.com secretmanager.googleapis.com storage.googleapis.com cloudtasks.googleapis.com cloudscheduler.googleapis.com iam.googleapis.com

echo "2. 저장할 곳 만들기"
have storage buckets describe "gs://$B" || g storage buckets create "gs://$B" --location=$R --uniform-bucket-level-access --public-access-prevention --soft-delete-duration=0
g storage buckets update "gs://$B" --lifecycle-file=deploy/lifecycle.json >/dev/null
have storage objects describe "gs://$B/data/keep" || printf keep | g storage cp - "gs://$B/data/keep"   # 서버에 붙일 폴더가 비어도 남아 있게 한다
have firestore databases describe --database="(default)" || g firestore databases create --location=$R --type=firestore-native >/dev/null
have artifacts repositories describe ticket --location=$R || g artifacts repositories create ticket --repository-format=docker --location=$R
g artifacts repositories set-cleanup-policies ticket --location=$R --policy=deploy/cleanup.json --no-dry-run >/dev/null
for who in ticket-web ticket-job ticket-build; do have iam service-accounts describe "$who@$P.iam.gserviceaccount.com" || g iam service-accounts create $who; done
if ! have secrets describe ticket-ai-key; then
  g secrets create ticket-ai-key --replication-policy=automatic
  printf none | g secrets versions add ticket-ai-key --data-file=-   # 진짜 열쇠는 deploy/ai_key.py 로 직접 넣는다
fi

echo "3. 서버마다 필요한 만큼만 허락하기"
allow() { for n in 1 2 3 4 5 6; do "$@" --condition=None >/dev/null 2>&1 && return; sleep 5; done; "$@" --condition=None >/dev/null; }
for who in $WEB $JOB; do
  allow g projects add-iam-policy-binding "$P" --member="serviceAccount:$who" --role=roles/datastore.user
  allow g secrets add-iam-policy-binding ticket-ai-key --member="serviceAccount:$who" --role=roles/secretmanager.secretAccessor
  g storage buckets add-iam-policy-binding "gs://$B" --member="serviceAccount:$who" --role=roles/storage.objectUser >/dev/null
done
allow g projects add-iam-policy-binding "$P" --member="serviceAccount:$JOB" --role=roles/logging.logWriter
allow g projects add-iam-policy-binding "$P" --member="serviceAccount:$MAKE" --role=roles/cloudbuild.builds.builder

echo "4. 묶음 만들기"
python -X utf8 deploy/pack.py >/dev/null
g builds submit dist/ticket.tar.gz --config=deploy/cloudbuild.yaml --gcs-source-staging-dir="gs://$B/build" --substitutions="_REPO=$REPO,_TAG=$NOW" --suppress-logs

echo "5. 올리기"
disk="name=data,type=cloud-storage,bucket=$B,mount-options=only-dir=data;uid=1000;gid=1000;implicit-dirs"
# 무거운 서버: 가벼운 서버의 부탁만 받고, 한 대가 한 번에 한 가지 일만 한다. 일할 때만 사용량이 쌓인다
g run deploy ticket-maker --region=$R --image="$REPO/heavy:$NOW" --service-account="$JOB" --cpu=8 --memory=12Gi --min-instances=0 --max-instances=3 --concurrency=1 --timeout=900 --cpu-throttling --cpu-boost --execution-environment=gen2 --no-allow-unauthenticated \
  --args="-m,uvicorn,app.job:server,--host,0.0.0.0,--port,8080,--log-level,warning" --startup-probe="tcpSocket.port=8080,periodSeconds=5,failureThreshold=48,timeoutSeconds=5" \
  --set-env-vars="TICKET_DOCS=$P,TICKET_THREADS=8" --set-secrets=ANTHROPIC_API_KEY=ticket-ai-key:latest --add-volume="$disk" --add-volume-mount=volume=data,mount-path=/data --quiet
g run services add-iam-policy-binding ticket-maker --region=$R --member="serviceAccount:$WEB" --role=roles/run.invoker >/dev/null
maker=$(g run services describe ticket-maker --region=$R --format='value(status.url)' | tr -d '\r')
have tasks queues describe ticket --location=$R || g tasks queues create ticket --location=$R
g tasks queues update ticket --location=$R --max-concurrent-dispatches=3 --max-attempts=6 --min-backoff=2s --max-backoff=20s >/dev/null 2>&1
g tasks queues add-iam-policy-binding ticket --location=$R --member="serviceAccount:$WEB" --role=roles/cloudtasks.enqueuer >/dev/null
g iam service-accounts add-iam-policy-binding "$WEB" --member="serviceAccount:$WEB" --role=roles/iam.serviceAccountUser >/dev/null
g run deploy ticket --region=$R --image="$REPO/light:$NOW" --service-account="$WEB" --cpu=4 --memory=4Gi --min-instances=0 --max-instances=1 --concurrency=40 --timeout=300 --cpu-throttling --cpu-boost --execution-environment=gen2 --allow-unauthenticated \
  --set-env-vars="^|^TICKET_DOCS=$P|TICKET_SPLIT=$maker|TICKET_QUEUE=projects/$P/locations/$R/queues/ticket|TICKET_SENDER=$WEB|TICKET_HOSTS=*.run.app" --set-secrets=ANTHROPIC_API_KEY=ticket-ai-key:latest --add-volume="$disk" --add-volume-mount=volume=data,mount-path=/data --quiet
url=$(g run services describe ticket --region=$R --format='value(status.url)' | tr -d '\r')
# 아무도 없으면 꺼졌다가 다시 켜지는 데 20초쯤 걸린다. 10분마다 한 번 두드려 깨어 있게 한다(결제 계정마다 3개까지 무료)
have scheduler jobs describe ticket-awake --location=$R || g scheduler jobs create http ticket-awake --location=$R --schedule="*/10 * * * *" --uri="$url/api/status" --http-method=GET --attempt-deadline=60s >/dev/null
echo "주소: $url"
