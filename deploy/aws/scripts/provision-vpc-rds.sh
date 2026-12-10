#!/usr/bin/env bash
# Option 2 (and the network + database for Option 3), built with the AWS CLI v2.
#
#   VPC 10.0.0.0/16
#   ├─ public-a  10.0.1.0/24   ─┐ route table "public": 0.0.0.0/0 -> Internet Gateway
#   ├─ public-b  10.0.2.0/24   ─┘   EC2 web server (web-sg: 80 from anywhere, 22 from your IP)
#   ├─ private-a 10.0.11.0/24  ─┐ route table "private": local only (no internet)
#   └─ private-b 10.0.12.0/24  ─┘   RDS MySQL (db-sg: 3306 from web-sg only)
#
# Usage:
#   REPO_URL=https://github.com/<you>/movie-rental-app.git KEY_NAME=<ec2-key-pair> \
#     bash deploy/aws/scripts/provision-vpc-rds.sh
#
# Optional: AWS_REGION (default us-east-1), PREFIX (default movie-rental),
#           CREATE_EC2=0 to build only the network and RDS (Option 3),
#           MY_IP (default: your current public IP), DB_PASSWORD (default: random).
# Writes every resource ID to ./<PREFIX>-aws.env, which teardown.sh reads. Keep that file private.
set -euo pipefail

REGION=${AWS_REGION:-us-east-1}
PREFIX=${PREFIX:-movie-rental}
CREATE_EC2=${CREATE_EC2:-1}
if [ "$CREATE_EC2" = 1 ]; then
  : "${REPO_URL:?Set REPO_URL to a git URL the instance can clone}"
  : "${KEY_NAME:?Set KEY_NAME to an existing EC2 key pair in $REGION}"
fi
MY_IP=${MY_IP:-$(curl -fsS https://checkip.amazonaws.com)}
DB_PASSWORD=${DB_PASSWORD:-$(openssl rand -base64 30 | tr -dc 'A-Za-z0-9' | head -c 24)}
STATE="./$PREFIX-aws.env"

aws() { command aws --region "$REGION" --output text "$@"; }
tags() { echo "ResourceType=$1,Tags=[{Key=Name,Value=$PREFIX-$2},{Key=Project,Value=$PREFIX}]"; }
save() { echo "$1=$2" >> "$STATE"; echo "   $1=$2"; }
step() { echo -e "\n==> $*"; }

[ -f "$STATE" ] && { echo "$STATE already exists: run teardown.sh first, or use another PREFIX."; exit 1; }
umask 077
echo "# $PREFIX resources in $REGION, created $(date -u +%FT%TZ)" > "$STATE"
save REGION "$REGION"
save PREFIX "$PREFIX"

step "Network: VPC, Internet Gateway, subnets"
AZ1=$(aws ec2 describe-availability-zones --filters Name=opt-in-status,Values=opt-in-not-required \
      --query 'AvailabilityZones[0].ZoneName')
AZ2=$(aws ec2 describe-availability-zones --filters Name=opt-in-status,Values=opt-in-not-required \
      --query 'AvailabilityZones[1].ZoneName')
VPC_ID=$(aws ec2 create-vpc --cidr-block 10.0.0.0/16 --tag-specifications "$(tags vpc vpc)" --query Vpc.VpcId)
save VPC_ID "$VPC_ID"
aws ec2 wait vpc-available --vpc-ids "$VPC_ID"
aws ec2 modify-vpc-attribute --vpc-id "$VPC_ID" --enable-dns-hostnames '{"Value":true}'

IGW_ID=$(aws ec2 create-internet-gateway --tag-specifications "$(tags internet-gateway igw)" \
         --query InternetGateway.InternetGatewayId)
save IGW_ID "$IGW_ID"
aws ec2 attach-internet-gateway --internet-gateway-id "$IGW_ID" --vpc-id "$VPC_ID"

subnet() {  # cidr az name
  aws ec2 create-subnet --vpc-id "$VPC_ID" --cidr-block "$1" --availability-zone "$2" \
      --tag-specifications "$(tags subnet "$3")" --query Subnet.SubnetId
}
PUB_A=$(subnet 10.0.1.0/24 "$AZ1" public-a);    save PUB_A "$PUB_A"
PUB_B=$(subnet 10.0.2.0/24 "$AZ2" public-b);    save PUB_B "$PUB_B"
PRIV_A=$(subnet 10.0.11.0/24 "$AZ1" private-a); save PRIV_A "$PRIV_A"
PRIV_B=$(subnet 10.0.12.0/24 "$AZ2" private-b); save PRIV_B "$PRIV_B"
for s in "$PUB_A" "$PUB_B"; do
  aws ec2 modify-subnet-attribute --subnet-id "$s" --map-public-ip-on-launch
done

step "Route tables"
PUB_RT=$(aws ec2 create-route-table --vpc-id "$VPC_ID" --tag-specifications "$(tags route-table public-rt)" \
         --query RouteTable.RouteTableId)
save PUB_RT "$PUB_RT"
aws ec2 create-route --route-table-id "$PUB_RT" --destination-cidr-block 0.0.0.0/0 --gateway-id "$IGW_ID" >/dev/null
PRIV_RT=$(aws ec2 create-route-table --vpc-id "$VPC_ID" --tag-specifications "$(tags route-table private-rt)" \
          --query RouteTable.RouteTableId)
save PRIV_RT "$PRIV_RT"
for s in "$PUB_A" "$PUB_B"; do aws ec2 associate-route-table --route-table-id "$PUB_RT" --subnet-id "$s" >/dev/null; done
for s in "$PRIV_A" "$PRIV_B"; do aws ec2 associate-route-table --route-table-id "$PRIV_RT" --subnet-id "$s" >/dev/null; done

step "Security groups"
WEB_SG=$(aws ec2 create-security-group --vpc-id "$VPC_ID" --group-name "$PREFIX-web-sg" \
         --description "Movie Rental web server: HTTP from anywhere, SSH from the admin IP" \
         --tag-specifications "$(tags security-group web-sg)" --query GroupId)
save WEB_SG "$WEB_SG"
aws ec2 authorize-security-group-ingress --group-id "$WEB_SG" --protocol tcp --port 80 --cidr 0.0.0.0/0 >/dev/null
aws ec2 authorize-security-group-ingress --group-id "$WEB_SG" --protocol tcp --port 22 --cidr "$MY_IP/32" >/dev/null
DB_SG=$(aws ec2 create-security-group --vpc-id "$VPC_ID" --group-name "$PREFIX-db-sg" \
        --description "Movie Rental database: MySQL from the web tier only" \
        --tag-specifications "$(tags security-group db-sg)" --query GroupId)
save DB_SG "$DB_SG"
aws ec2 authorize-security-group-ingress --group-id "$DB_SG" --protocol tcp --port 3306 --source-group "$WEB_SG" >/dev/null

step "RDS for MySQL in the private subnets (takes 5–15 minutes)"
aws rds create-db-subnet-group --db-subnet-group-name "$PREFIX-db-subnets" \
    --db-subnet-group-description "Movie Rental private subnets" --subnet-ids "$PRIV_A" "$PRIV_B" >/dev/null
save DB_SUBNET_GROUP "$PREFIX-db-subnets"
ENGINE_VERSION=$(aws rds describe-db-engine-versions --engine mysql \
                 --query "DBEngineVersions[?starts_with(EngineVersion, '8.4')] | [-1].EngineVersion")
aws rds create-db-instance --db-instance-identifier "$PREFIX-db" \
    --engine mysql --engine-version "$ENGINE_VERSION" --db-instance-class db.t4g.micro \
    --allocated-storage 20 --storage-type gp3 --storage-encrypted \
    --master-username admin --master-user-password "$DB_PASSWORD" --db-name movie_rental \
    --db-subnet-group-name "$PREFIX-db-subnets" --vpc-security-group-ids "$DB_SG" \
    --no-publicly-accessible --no-multi-az --backup-retention-period 1 \
    --tags "Key=Project,Value=$PREFIX" >/dev/null
save DB_ID "$PREFIX-db"
save DB_USER admin
save DB_PASSWORD "$DB_PASSWORD"
aws rds wait db-instance-available --db-instance-identifier "$PREFIX-db"
DB_HOST=$(aws rds describe-db-instances --db-instance-identifier "$PREFIX-db" --query 'DBInstances[0].Endpoint.Address')
save DB_HOST "$DB_HOST"

if [ "$CREATE_EC2" != 1 ]; then
  step "Done (network + RDS only). Resource IDs are in $STATE"
  exit 0
fi

step "EC2 web server (Ubuntu 24.04) in public-a"
AMI=$(aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
      --query Parameter.Value)
USER_DATA=$(mktemp)
cat > "$USER_DATA" <<EOF
#!/bin/bash
# Runs once at first boot. Output: /var/log/cloud-init-output.log
set -euxo pipefail
apt-get update -y && apt-get install -y git
git clone --depth 1 $REPO_URL /opt/movie-rental
DB_MODE=rds DB_HOST=$DB_HOST DB_USER=admin DB_PASSWORD=$DB_PASSWORD \
  bash /opt/movie-rental/deploy/aws/scripts/setup-ec2.sh
EOF
INSTANCE_ID=$(aws ec2 run-instances --image-id "$AMI" --instance-type t3.micro --key-name "$KEY_NAME" \
    --subnet-id "$PUB_A" --security-group-ids "$WEB_SG" --user-data "file://$USER_DATA" \
    --metadata-options HttpTokens=required \
    --tag-specifications "$(tags instance web)" --query 'Instances[0].InstanceId')
rm -f "$USER_DATA"
save INSTANCE_ID "$INSTANCE_ID"
aws ec2 wait instance-running --instance-ids "$INSTANCE_ID"
PUBLIC_IP=$(aws ec2 describe-instances --instance-ids "$INSTANCE_ID" --query 'Reservations[0].Instances[0].PublicIpAddress')
save PUBLIC_IP "$PUBLIC_IP"

step "Done. The instance is installing the app (about 3–5 minutes)."
echo "   Watch it:  ssh -i <key>.pem ubuntu@$PUBLIC_IP 'tail -f /var/log/cloud-init-output.log'"
echo "   Then open: http://$PUBLIC_IP/"
echo "   Clean up:  bash deploy/aws/scripts/teardown.sh $STATE"
