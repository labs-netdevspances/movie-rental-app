# Lab 1: Everything on a single EC2 instance

**Goal:** run the whole app (nginx, gunicorn and MySQL) on one Ubuntu server in the default VPC.

**You'll learn:** launching EC2 instances, AMIs, instance types, key pairs, security groups, user data (cloud-init), systemd services, and why "one box" is fragile.

```mermaid
flowchart LR
    U[Students' browsers] -->|HTTP 80| SG
    A[You] -->|SSH 22<br/>your IP only| SG
    subgraph VPC["Default VPC"]
      subgraph SG["Security group: movie-rental-single-sg"]
        subgraph EC2["EC2 t3.micro · Ubuntu 24.04"]
          N[nginx :80] --> G[gunicorn :8000] --> M[(MySQL 8 :3306<br/>localhost only)]
        end
      end
    end
```

---

## Part A: Launch the instance (console)

1. Open **EC2 → Instances → Launch instances**.
2. **Name:** `movie-rental-single`.
3. **AMI:** *Ubuntu Server 24.04 LTS (HVM), SSD Volume Type*, 64-bit (x86).
4. **Instance type:** `t3.micro`, or `t2.micro` if that is what your free tier offers. Both have 1 GB of RAM, which is enough for this app and MySQL.
5. **Key pair:** choose yours.
6. **Network settings → Edit:**
   - VPC: the *default* VPC. Subnet: *No preference*. **Auto-assign public IP: Enable.**
   - **Create security group** named `movie-rental-single-sg` with these inbound rules:

     | Type | Port | Source | Why |
     |---|---|---|---|
     | SSH | 22 | **My IP** | So only you can log in |
     | HTTP | 80 | Anywhere (0.0.0.0/0) | The website |

   > MySQL (3306) is **not** opened. The database listens only on `localhost`, inside the instance.
7. **Storage:** 8 GB gp3 is enough.
8. **Advanced details → User data:** paste the script below. Replace the clone URL with your repository if you use a fork.

   ```bash
   #!/bin/bash
   # Runs once, as root, on first boot. Log: /var/log/cloud-init-output.log
   set -euxo pipefail
   apt-get update -y && apt-get install -y git
   git clone --depth 1 https://github.com/labs-netdevspances/movie-rental-app.git /opt/movie-rental
   DB_MODE=local bash /opt/movie-rental/deploy/aws/scripts/setup-ec2.sh
   ```
9. Click **Launch instance**.

## Part B: Watch it boot

Wait until the instance state is *Running* and status checks show *2/2 passed*. Copy the **Public IPv4 address**, then:

```bash
ssh -i my-key.pem ubuntu@<PUBLIC_IP>
sudo tail -f /var/log/cloud-init-output.log      # wait for "==> Done. Open http://..."
```

It takes about 3–5 minutes. Then open `http://<PUBLIC_IP>/` in your browser.

**Sign in** as `jane@example.com / Customer123!` (customer) or `admin@example.com / Admin123!` (admin).

## Part C: Look around the server

Run these over SSH and explain what each result shows:

```bash
systemctl status movie-rental nginx mysql        # three services, all enabled at boot
sudo ss -tlnp | grep -E ':80|:8000|:3306'        # who listens where? (note 127.0.0.1 vs 0.0.0.0)
curl -s localhost/healthz                         # {"status":"ok"}
sudo cat /etc/nginx/sites-available/movie-rental  # reverse proxy + /static
sudo cat /etc/systemd/system/movie-rental.service
sudo journalctl -u movie-rental -f                # live gunicorn access log; click around the site
sudo mysql movie_rental -e "SELECT title, release_year FROM movies ORDER BY imdb_rating DESC LIMIT 5;"
```

**Prove the database is not exposed.** From your laptop, run `nc -vz <PUBLIC_IP> 3306`. It times out, and there are two reasons: the security group has no 3306 rule, and MySQL listens only on `127.0.0.1`. That is defense in depth.

## Part D: Break it, learn from it

| Experiment | Expected result | Lesson |
|---|---|---|
| `sudo systemctl stop movie-rental`, reload the page | nginx returns **502 Bad Gateway** | nginx is up, but its upstream is down |
| `sudo systemctl start movie-rental` | Site is back | systemd manages the process |
| `sudo reboot`, wait 1 minute | Site comes back by itself | The services are `enabled` |
| **Stop** the instance, then **Start** it in the console | The site works, but on a **new public IP** | Public IPs aren't permanent; use an **Elastic IP** |
| Remove the HTTP rule from the security group | Browser times out (no error page) | Security groups drop traffic silently |

## Part E: Deploy a code change

```bash
cd /opt/movie-rental
sudo -u movierental git pull     # or edit a template, e.g. app/templates/main/index.html
sudo DB_MODE=local bash deploy/aws/scripts/setup-ec2.sh   # rerunning updates dependencies and restarts the app
```

Discuss it: the site is briefly down during the restart. How would you deploy with zero downtime? (Lab 3 answers this.)

---

## Alternative: AWS CLI

```bash
REGION=us-east-1
cat > user-data.sh <<'EOF'
#!/bin/bash
set -euxo pipefail
apt-get update -y && apt-get install -y git
git clone --depth 1 https://github.com/labs-netdevspances/movie-rental-app.git /opt/movie-rental
DB_MODE=local bash /opt/movie-rental/deploy/aws/scripts/setup-ec2.sh
EOF

VPC_ID=$(aws ec2 describe-vpcs --region $REGION --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SG_ID=$(aws ec2 create-security-group --region $REGION --vpc-id $VPC_ID --group-name movie-rental-single-sg \
        --description "Movie Rental single instance" --query GroupId --output text)
aws ec2 authorize-security-group-ingress --region $REGION --group-id $SG_ID --protocol tcp --port 80 --cidr 0.0.0.0/0
aws ec2 authorize-security-group-ingress --region $REGION --group-id $SG_ID --protocol tcp --port 22 \
        --cidr "$(curl -fsS https://checkip.amazonaws.com)/32"

AMI=$(aws ssm get-parameter --region $REGION \
      --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
      --query Parameter.Value --output text)
INSTANCE_ID=$(aws ec2 run-instances --region $REGION --image-id $AMI --instance-type t3.micro \
      --key-name my-key --security-group-ids $SG_ID --user-data file://user-data.sh \
      --metadata-options HttpTokens=required \
      --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=movie-rental-single}]' \
      --query 'Instances[0].InstanceId' --output text)
aws ec2 wait instance-running --region $REGION --instance-ids $INSTANCE_ID
aws ec2 describe-instances --region $REGION --instance-ids $INSTANCE_ID \
      --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
```

## Troubleshooting

| Symptom | Check |
|---|---|
| Browser times out | Is there an inbound rule for 80? Are you using `http://`, not `https://`? Is the instance in a public subnet with a public IP? |
| `502 Bad Gateway` | `sudo journalctl -u movie-rental -n 50` |
| Page never loads after 10 minutes | `sudo tail -100 /var/log/cloud-init-output.log`. Usually `git clone` failed because the repo is private. |
| SSH `Permission denied (publickey)` | User is `ubuntu`; run `chmod 400` on the key; check you chose the right key pair |
| SSH times out | Your IP changed. Update the SSH rule to *My IP* again. |

## Cleanup

Terminate the instance (**EC2 → Instances → Terminate**), then delete the `movie-rental-single-sg` security group. If you allocated an Elastic IP, **release** it, because unattached EIPs are billed.

## Discussion questions

1. The instance's disk fails. What happens to the rentals and users? What would you need to add?
2. Traffic grows 10×. What can you scale here, and what stops you from adding a second instance?
3. Where is the database password stored? Who can read it? (`ls -l /opt/movie-rental/.env`)
4. What does user data give you compared with installing by hand over SSH? What is still missing?

## Stretch goals

- Attach an **Elastic IP** and point a domain name at it.
- Add HTTPS with Let's Encrypt (`sudo apt install certbot python3-certbot-nginx && sudo certbot --nginx`). Then add `SESSION_COOKIE_SECURE=1` to `.env` and restart the app.
- Back up the database to S3 with `mysqldump` + `aws s3 cp` on a cron job, using an **IAM instance role** (no access keys on the box).
- Create an **AMI** from the instance and launch a copy. What is shared between the copies and what isn't?
