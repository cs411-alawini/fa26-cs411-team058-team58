#!/usr/bin/env bash
# Deploys the Flask app to a Compute Engine VM in the same GCP project as the
# Cloud SQL database. Run from anywhere inside the repo:
#
#   deploy/deploy.sh
#
# First run: reserves a static IP, opens port 80, creates the VM.
# Later runs: uploads the current app/ code and reboots the VM to pick it up.
# Needs gcloud signed in with Editor on the project, and app/.env for the DB password.
set -euo pipefail

PROJECT=cs411-team58
REGION=us-central1
ZONE=us-central1-a
VM=trivia-web
SQL_INSTANCE=cs411-team58:us-central1:cs411-team58-v2

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

env_value() { grep "^$1=" "$ROOT/app/.env" | cut -d= -f2- | tr -d '\n'; }

COPYFILE_DISABLE=1 tar -czf - -C "$ROOT/app" app.py requirements.txt static | base64 > "$TMP/app-bundle"

gcloud services enable compute.googleapis.com --project "$PROJECT"

if ! gcloud compute addresses describe trivia-ip --project "$PROJECT" --region "$REGION" >/dev/null 2>&1; then
  gcloud compute addresses create trivia-ip --project "$PROJECT" --region "$REGION"
fi
IP="$(gcloud compute addresses describe trivia-ip --project "$PROJECT" --region "$REGION" --format='value(address)')"

if ! gcloud compute firewall-rules describe trivia-allow-http --project "$PROJECT" >/dev/null 2>&1; then
  gcloud compute firewall-rules create trivia-allow-http --project "$PROJECT" \
    --network default --allow tcp:80 --source-ranges 0.0.0.0/0 --target-tags trivia-web
fi

if gcloud compute instances describe "$VM" --project "$PROJECT" --zone "$ZONE" >/dev/null 2>&1; then
  gcloud compute instances add-metadata "$VM" --project "$PROJECT" --zone "$ZONE" \
    --metadata-from-file "startup-script=$ROOT/deploy/vm-startup.sh,app-bundle=$TMP/app-bundle"
  gcloud compute instances reset "$VM" --project "$PROJECT" --zone "$ZONE"
else
  env_value DB_PASSWORD > "$TMP/db-password"
  gcloud compute instances create "$VM" --project "$PROJECT" --zone "$ZONE" \
    --machine-type e2-micro --image-family debian-12 --image-project debian-cloud \
    --tags trivia-web --address "$IP" --scopes cloud-platform \
    --metadata "sql-instance=$SQL_INSTANCE,db-name=$(env_value DB_NAME),db-user=$(env_value DB_USER)" \
    --metadata-from-file "startup-script=$ROOT/deploy/vm-startup.sh,app-bundle=$TMP/app-bundle,db-password=$TMP/db-password"
  echo "After http://$IP/api/health responds, remove the password from metadata:"
  echo "  gcloud compute instances remove-metadata $VM --project $PROJECT --zone $ZONE --keys db-password"
fi

echo "App URL: http://$IP/"
echo "Boot log: gcloud compute instances get-serial-port-output $VM --project $PROJECT --zone $ZONE | grep -A40 'trivia startup'"
