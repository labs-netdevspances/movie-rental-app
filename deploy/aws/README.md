# Deploying Movie Rental on AWS: three labs

These labs deploy the same Flask + MySQL app three ways, from simplest to most managed. Each one keeps the earlier lab's ideas and adds new ones, so do them in order.

| | [Option 1](01-single-ec2.md) | [Option 2](02-vpc-ec2-rds.md) | [Option 3](03-elastic-beanstalk-rds.md) |
|---|---|---|---|
| **Architecture** | One EC2 instance runs everything | Custom VPC, EC2 in a public subnet, RDS in private subnets | Elastic Beanstalk (ALB + Auto Scaling) and the RDS database from Option 2 |
| **Where MySQL runs** | On the instance | Amazon RDS for MySQL | Amazon RDS for MySQL |
| **You build the network** | No, you use the default VPC | Yes: VPC, subnets, IGW, route tables, security groups | You reuse the Option 2 network |
| **You manage the OS and web server** | Yes | Yes | No, Elastic Beanstalk does |
| **Survives losing the instance** | No, the data is gone too | Yes, the data stays in RDS | Yes, and a replacement instance launches on its own |
| **Time** | About 30 minutes | About 90 minutes | About 60 minutes |
| **What you learn** | EC2, AMIs, key pairs, security groups, user data, Linux services | VPC design, routing, public vs private subnets, SG-to-SG rules, RDS | PaaS, load balancers, health checks, auto scaling, environment properties, rolling deploys |

## How the app runs on a server

The application stack is the same in all three options. Only where the pieces run changes.

```mermaid
flowchart LR
    U[Browser] -->|HTTP :80| N[nginx]
    N -->|/static/*| S[(app/static files)]
    N -->|everything else| G[gunicorn :8000<br/>Flask app]
    G -->|MySQL :3306| D[(MySQL<br/>movie_rental)]
```

- **nginx** receives the requests. It serves images and CSS itself and passes the rest to gunicorn.
- **gunicorn** runs the Flask app (`run:app`) with 2 worker processes.
- **MySQL** holds the data. The app creates the tables (`flask init-db`) and loads the 22 sample movies (`flask seed`).
- Configuration comes from **environment variables** (or an `.env` file): `SECRET_KEY`, `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE` and the optional `MYSQL_SSL_CA`.
- `GET /healthz` returns `{"status": "ok"}` only when the database answers. Load balancers use it as the health check.

## Files in this folder

| File | Used in | What it does |
|---|---|---|
| [`scripts/setup-ec2.sh`](scripts/setup-ec2.sh) | 1, 2 | Installs the app on Ubuntu 24.04: Python venv, gunicorn as a systemd service, nginx, and a local MySQL (`DB_MODE=local`) or RDS (`DB_MODE=rds`). You can run it again safely. |
| [`scripts/provision-vpc-rds.sh`](scripts/provision-vpc-rds.sh) | 2, 3 | Builds the Option 2 infrastructure with the AWS CLI: VPC, subnets, IGW, route tables, security groups, RDS and EC2. |
| [`scripts/teardown.sh`](scripts/teardown.sh) | 2, 3 | Deletes everything the provision script created. |
| [`scripts/eb-db-setup.sh`](scripts/eb-db-setup.sh) | 3 | Elastic Beanstalk runs it on each deploy to create the tables and load the catalog. |
| [`/Procfile`](../../Procfile), [`/.ebextensions/`](../../.ebextensions), [`/.ebignore`](../../.ebignore) | 3 | Elastic Beanstalk packaging: the start command, static files, the health check path and the DB setup hook. |

## Before you start

1. **An AWS account** with permission to use EC2, VPC, RDS, Elastic Beanstalk and IAM. Use a sandbox or training account, not production.
2. **A region.** The labs use `us-east-1`. Any region works if you use the same one throughout.
3. **An EC2 key pair** in that region (EC2 → Key pairs → Create key pair, `.pem`). Then run `chmod 400 my-key.pem`.
4. **For the CLI paths:** [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), configured with `aws configure`. Check it with `aws sts get-caller-identity`. Option 3 also needs the [EB CLI](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/eb-cli3-install.html): `pip install awsebcli`.
5. **Access to the code.** The instances run `git clone` on the repository, so it must be reachable from AWS:
   - Public repository: nothing to do.
   - Private repository: each student forks it into their own **public** repo, or the instructor publishes a public copy. Then replace the clone URL in the labs with your own.

## Cost and cleanup

Approximate on-demand prices in us-east-1. Check the [AWS Pricing Calculator](https://calculator.aws/) for your region and today's prices.

| Resource | Approximate cost | Used in |
|---|---|---|
| EC2 `t3.micro` | ~$0.0104/hour (~$7.50/month) | 1, 2, 3 |
| Public IPv4 address | ~$0.005/hour per address | 1, 2, 3 (ALB uses 2 or more) |
| RDS `db.t4g.micro` + 20 GB gp3 | ~$0.016/hour + ~$2.30/month | 2, 3 |
| Application Load Balancer | ~$0.0225/hour + usage (~$16+/month) | 3 (skip it with `--single`) |

Free tier and credits for new accounts can cover most of this. A forgotten RDS instance or load balancer still adds up, so **delete everything at the end of each lab.** Each lab ends with a cleanup section.

## Security notes for the classroom

- The labs load **demo accounts with published passwords**, such as `admin@example.com / Admin123!`, so students can log in right away. Anyone who finds the URL can log in too. Tear the lab down afterwards, or set `LOAD_DEMO_DATA=0` and create an admin with `flask create-admin`.
- The site is served over plain HTTP. HTTPS (ACM certificate + ALB, or Let's Encrypt on nginx) is a stretch exercise in Labs 1 and 3. Once HTTPS is on, set `SESSION_COOKIE_SECURE=1`.
- SSH is opened only to **your own IP** (`/32`). Never open port 22 or 3306 to `0.0.0.0/0`.
