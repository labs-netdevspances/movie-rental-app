# Lab 3: Elastic Beanstalk + RDS

**Goal:** stop managing servers. Give Elastic Beanstalk (EB) a zip of the code, and it creates the load balancer, Auto Scaling group, EC2 instances, nginx, gunicorn and health monitoring. The database stays in the **RDS instance and VPC from Lab 2**.

**You'll learn:** platform-as-a-service, Application Load Balancers, target health checks, Auto Scaling, environment properties (12-factor config), `.ebextensions`, deployment policies, and why the database should live **outside** the EB environment.

```mermaid
flowchart TB
    Internet((Internet)) -->|HTTP 80| ALB
    subgraph VPC["movie-rental-vpc · 10.0.0.0/16 (from Lab 2)"]
      subgraph EB["Elastic Beanstalk environment: movie-rental-env"]
        ALB["Application Load Balancer<br/>public-a + public-b<br/>health check: GET /healthz"]
        subgraph ASG["Auto Scaling group (min 1, max 2) · public-a / public-b"]
          I1["EC2 · Amazon Linux 2023<br/>nginx → gunicorn (Procfile)<br/>SGs: EB-managed + eb-app-sg"]
          I2["EC2 (when scaled)"]
        end
        ALB --> I1 & I2
      end
      RDS[("RDS MySQL · private-a/b<br/>db-sg: 3306 from web-sg, eb-app-sg")]
      I1 & I2 -->|3306| RDS
    end
```

> **Why not let EB create the database?** EB can add an RDS instance *inside* the environment, but then it shares the environment's lifecycle: terminating or rebuilding the environment **deletes the database**. AWS recommends creating RDS separately and passing the connection details as environment properties, which is what this lab does.

## What's in the repo for EB

| File | Purpose |
|---|---|
| [`Procfile`](../../Procfile) | `web: gunicorn --bind 127.0.0.1:8000 --workers 2 run:app`, the start command. EB's nginx proxies to port 8000. |
| [`.ebextensions/01-flask.config`](../../.ebextensions/01-flask.config) | nginx serves `/static` directly, and the load balancer health check uses `/healthz` |
| [`.ebextensions/02-database.config`](../../.ebextensions/02-database.config) | On each deploy, one instance (`leader_only`) runs [`eb-db-setup.sh`](scripts/eb-db-setup.sh): create the tables and load the catalog |
| [`.ebignore`](../../.ebignore) | Keeps `.venv`, `.env`, tests and git data out of the upload |
| `requirements.txt` | EB installs these dependencies into a virtualenv on each instance |

Configuration comes from **environment properties**: `SECRET_KEY`, `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE` and `LOAD_DEMO_DATA`. There is no `.env` file on EB.

---

## Part A: Prerequisites

1. **Lab 2's VPC and RDS still exist.** You don't need the Lab 2 EC2 instance; you can terminate it. If you tore Lab 2 down, recreate only the network and the database:
   ```bash
   CREATE_EC2=0 bash deploy/aws/scripts/provision-vpc-rds.sh     # writes movie-rental-aws.env
   ```
2. **A security group for the EB instances**, which the DB accepts:
   ```bash
   source movie-rental-aws.env           # or set VPC_ID, DB_SG, REGION yourself
   EB_APP_SG=$(aws ec2 create-security-group --region $REGION --vpc-id $VPC_ID \
       --group-name movie-rental-eb-app-sg --description "Movie Rental EB instances (DB access)" \
       --query GroupId --output text)
   aws ec2 authorize-security-group-ingress --region $REGION --group-id $DB_SG \
       --protocol tcp --port 3306 --source-group $EB_APP_SG
   echo "EB_APP_SG=$EB_APP_SG" >> movie-rental-aws.env     # so teardown.sh deletes it too
   ```
   In the console: create `movie-rental-eb-app-sg` with **no inbound rules**, then add an inbound rule to `movie-rental-db-sg`: MySQL 3306 from `movie-rental-eb-app-sg`.

   > EB also creates its *own* instance security group, which allows port 80 from the load balancer. `eb-app-sg` exists only to give the instances an identity the DB trusts.
3. **IAM instance profile** `aws-elasticbeanstalk-ec2-role`. Check *IAM → Roles*; it may already exist. If not, create it: **Create role → AWS service → EC2**, attach the **`AWSElasticBeanstalkWebTier`** policy, and name it `aws-elasticbeanstalk-ec2-role`. EB also needs a **service role**; the console creates `aws-elasticbeanstalk-service-role` for you.

## Part B: Deploy with the console

1. Build the bundle from the repository root:
   ```bash
   git archive -o movie-rental.zip HEAD     # committed files only, so no .venv or .env
   ```
2. **Elastic Beanstalk → Create application.**
   - **Environment tier:** Web server environment. Application name `movie-rental`, environment `movie-rental-env`.
   - **Platform:** Managed → **Python**, branch **Python 3.12 running on 64-bit Amazon Linux 2023**.
   - **Application code:** Upload your code → `movie-rental.zip`, version label `v1`.
   - **Presets:** **High availability** (with a load balancer). *Single instance* is cheaper but has no ALB.
3. **Service access:** use or create the service role; EC2 instance profile `aws-elasticbeanstalk-ec2-role`; EC2 key pair: yours (optional, for SSH).
4. **Networking, database and tags:**
   - VPC: `movie-rental-vpc`
   - Instance settings: **Public IP address: Activated**; subnets **public-a and public-b**
   - **Database: leave it off.** You use the RDS instance from Lab 2.
5. **Instance traffic and scaling:**
   - EC2 security groups: add **`movie-rental-eb-app-sg`**
   - Capacity: Auto scaling group, **min 1, max 2**, instance type **t3.micro** (remove the others)
   - Load balancer: **Application**, **public**, subnets **public-a and public-b**
6. **Updates, monitoring and logging → Environment properties.** Add:

   | Name | Value |
   |---|---|
   | `SECRET_KEY` | a long random string (`openssl rand -hex 32`) |
   | `MYSQL_HOST` | your RDS endpoint |
   | `MYSQL_USER` | `admin` |
   | `MYSQL_PASSWORD` | the master password |
   | `MYSQL_DATABASE` | `movie_rental` |
   | `LOAD_DEMO_DATA` | `1` (loads the demo accounts) |

7. **Submit.** Wait about 5–10 minutes for *Health: Ok*, then open the environment's URL (`movie-rental-env.xxxx.us-east-1.elasticbeanstalk.com`).

## Part B (alternative): EB CLI

```bash
pip install awsebcli
source movie-rental-aws.env

eb init movie-rental --region $REGION -p "Python 3.12 running on 64bit Amazon Linux 2023" -k my-key

eb create movie-rental-env \
  --elb-type application --instance_type t3.micro \
  --instance_profile aws-elasticbeanstalk-ec2-role \
  --vpc.id $VPC_ID --vpc.publicip --vpc.elbpublic \
  --vpc.ec2subnets $PUB_A,$PUB_B --vpc.elbsubnets $PUB_A,$PUB_B \
  --vpc.securitygroups $EB_APP_SG \
  --envvars "SECRET_KEY=$(openssl rand -hex 32),MYSQL_HOST=$DB_HOST,MYSQL_USER=$DB_USER,MYSQL_PASSWORD=$DB_PASSWORD,MYSQL_DATABASE=movie_rental,LOAD_DEMO_DATA=1"

eb status        # CNAME = your URL
eb open          # opens it in the browser
```

> `eb init` asks no questions when you pass the options above. Run `eb platform list` to see the exact platform names available in your region.

## Part C: Explore what EB built

- **EC2 → Load balancers / Target groups:** the target group health check is `/healthz`. Find the healthy targets.
- **EC2 → Auto Scaling groups:** min, max and desired capacity, launch template, subnets.
- **CloudFormation → Stacks:** EB builds everything with a CloudFormation stack (`awseb-e-…`). Open its *Resources* tab.
- **Logs:** `eb logs`, or *Logs → Request logs* in the console. On an instance (`eb ssh`):
  - `/var/log/web.stdout.log`: gunicorn and the app
  - `/var/log/eb-engine.log`: the deployment steps
  - `/var/log/cfn-init-cmd.log`: output of the `container_commands` (DB setup)
  - `/var/log/nginx/access.log`

## Part D: Operate it

| Exercise | How | What to observe |
|---|---|---|
| **Deploy a change** | Edit a template (for example the hero text in `app/templates/main/index.html`), commit, then `eb deploy` (or upload a new zip as `v2`) | Events tab: new version, health during the deploy |
| **Scale out** | `eb scale 2` (or Configuration → Capacity → min 2) | Second instance in the other AZ; the ALB spreads requests (watch both logs) |
| **Self-healing** | Terminate one instance in the EC2 console | The ASG launches a replacement; the site stays up with 2 instances |
| **Config change** | `eb setenv RENTAL_DEFAULT_DAYS=5`, then open a checkout page | The environment restarts with the new value, without a code deploy |
| **Health check failure** | `eb setenv MYSQL_PASSWORD=wrong` | `/healthz` returns 503, targets go *unhealthy*, health turns *Severe*. Set it back. |
| **Roll back** | *Application versions* → select `v1` → Deploy | Instant rollback to a known-good bundle |

## Troubleshooting

| Symptom | Check |
|---|---|
| Health *Severe*, `/healthz` returns 503 | DB unreachable: does db-sg allow `eb-app-sg`? Are the instances actually in that group? Are the env properties right? |
| Deploy fails at `container_commands` | `eb logs` → `cfn-init-cmd.log` and `eb-engine.log` |
| 502 from nginx | `web.stdout.log`. Is the Procfile at the **root** of the zip? (`unzip -l movie-rental.zip \| head`) |
| Instances can't install packages | No public IP or no IGW route: the subnets must be public-a/b with "Public IP address: Activated" |
| `eb create` says the instance profile is missing | Part A, step 3 |
| Static files 404 | `01-flask.config` must be in `.ebextensions/` at the zip root |

## Cleanup

```bash
eb terminate movie-rental-env       # removes ALB, ASG, instances, EB security groups (about 5 minutes)
bash deploy/aws/scripts/teardown.sh ./movie-rental-aws.env   # RDS, eb-app-sg and the Lab 2 network
```

Without the CLI, terminate the environment in the EB console, then follow Lab 2's cleanup. You can also delete the EB *application* and its stored versions (in the S3 bucket `elasticbeanstalk-<region>-<account>`).

## Discussion questions

1. Compare the three labs. Who patches the OS, who restarts gunicorn, and who replaces a dead instance in each one?
2. Why must the app keep **no state on the instance** for auto scaling to work? Where does this app keep sessions? (Hint: signed cookies with `SECRET_KEY`. What breaks if each instance had a different key?)
3. `container_commands` uses `leader_only: true`. What could go wrong if every instance ran the DB setup at the same time?
4. The instances are in public subnets, so they get public IPs. What would it take to move them to private subnets? What would it cost?
5. When would you choose EB, ECS/Fargate, or plain EC2 + Terraform?

## Stretch goals

- **HTTPS:** request an ACM certificate for your domain, add a 443 listener on the ALB, redirect 80 → 443, then `eb setenv SESSION_COOKIE_SECURE=1`.
- **TLS to RDS on EB:** commit the CA bundle (`curl -o rds-ca.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem`), redeploy, then `eb setenv MYSQL_SSL_CA=/var/app/current/rds-ca.pem`.
- Switch the **deployment policy** to *Rolling* or *Immutable* (Configuration → Rolling updates and deployments) and compare downtime with *All at once*.
- Add a **scaling trigger** on CPU or request count, and load-test with `hey` or `ab` to watch it scale.
- Move the DB password to **Secrets Manager** and read it at startup with the instance role.
