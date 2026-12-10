#!/usr/bin/env bash
# Deletes everything provision-vpc-rds.sh created (and the Option 3 app security group, if added).
# Terminate any Elastic Beanstalk environment in the VPC first: `eb terminate <env-name>`.
#
# Usage: bash deploy/aws/scripts/teardown.sh ./movie-rental-aws.env
set -uo pipefail   # no -e: keep going if a resource is already gone

STATE=${1:-./movie-rental-aws.env}
[ -f "$STATE" ] || { echo "State file $STATE not found."; exit 1; }
# shellcheck disable=SC1090
source "$STATE"

aws() { command aws --region "$REGION" --output text "$@"; }
step() { echo -e "\n==> $*"; }
has() { [ -n "${!1:-}" ]; }

read -r -p "Delete ALL $PREFIX resources in $REGION, including the database? Type 'yes': " ok
[ "$ok" = yes ] || exit 1

if has INSTANCE_ID; then
  step "Terminating EC2 instance $INSTANCE_ID"
  aws ec2 terminate-instances --instance-ids "$INSTANCE_ID" >/dev/null
  aws ec2 wait instance-terminated --instance-ids "$INSTANCE_ID"
fi

if has DB_ID; then
  step "Deleting RDS instance $DB_ID (no final snapshot; takes several minutes)"
  aws rds delete-db-instance --db-instance-identifier "$DB_ID" \
      --skip-final-snapshot --delete-automated-backups >/dev/null
  aws rds wait db-instance-deleted --db-instance-identifier "$DB_ID"
fi
has DB_SUBNET_GROUP && aws rds delete-db-subnet-group --db-subnet-group-name "$DB_SUBNET_GROUP"

step "Deleting security groups"
for sg in ${DB_SG:-} ${EB_APP_SG:-} ${WEB_SG:-}; do   # db-sg first: it references the others
  aws ec2 delete-security-group --group-id "$sg" && echo "   deleted $sg"
done

step "Deleting subnets, route tables, Internet Gateway and VPC"
for s in ${PUB_A:-} ${PUB_B:-} ${PRIV_A:-} ${PRIV_B:-}; do aws ec2 delete-subnet --subnet-id "$s"; done
for rt in ${PUB_RT:-} ${PRIV_RT:-}; do aws ec2 delete-route-table --route-table-id "$rt"; done
if has IGW_ID; then
  aws ec2 detach-internet-gateway --internet-gateway-id "$IGW_ID" --vpc-id "$VPC_ID"
  aws ec2 delete-internet-gateway --internet-gateway-id "$IGW_ID"
fi
if aws ec2 delete-vpc --vpc-id "$VPC_ID"; then
  mv "$STATE" "$STATE.deleted"
  step "All gone. State file renamed to $STATE.deleted"
else
  echo "The VPC could not be deleted yet: something still uses it (an EB environment? a leftover ENI?)."
  echo "Fix that, then run this script again."
fi
