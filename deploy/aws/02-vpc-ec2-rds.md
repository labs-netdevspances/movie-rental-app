# Lab 2: Your own VPC, with EC2 and RDS

**Goal:** build the network yourself, run the web server in a **public subnet**, and move the database to **Amazon RDS for MySQL** in **private subnets** that cannot be reached from the internet.

**You'll learn:** VPC CIDR planning, subnets and Availability Zones, Internet Gateways, route tables, public vs private subnets, chaining security groups (SG → SG), RDS subnet groups, and TLS to the database.

```mermaid
flowchart TB
    Internet((Internet)) <--> IGW[Internet Gateway]
    subgraph VPC["VPC movie-rental-vpc · 10.0.0.0/16"]
      IGW
      subgraph AZa["Availability Zone A"]
        PA["public-a · 10.0.1.0/24<br/>EC2 web server<br/>(web-sg)"]
        RA["private-a · 10.0.11.0/24<br/>RDS MySQL primary<br/>(db-sg)"]
      end
      subgraph AZb["Availability Zone B"]
        PB["public-b · 10.0.2.0/24<br/>(spare, for Lab 3's load balancer)"]
        RB["private-b · 10.0.12.0/24<br/>(required by the DB subnet group)"]
      end
      PRT{{"public-rt<br/>10.0.0.0/16 → local<br/>0.0.0.0/0 → IGW"}}
      VRT{{"private-rt<br/>10.0.0.0/16 → local<br/>(no internet route)"}}
    end
    IGW --- PRT
    PRT -.associated.- PA & PB
    VRT -.associated.- RA & RB
    PA -->|"MySQL 3306<br/>allowed: source = web-sg"| RA
```

### Address plan

| Resource | CIDR / value | Notes |
|---|---|---|
| VPC | `10.0.0.0/16` | 65,536 addresses. Enable **DNS hostnames**. |
| public-a | `10.0.1.0/24` (AZ a) | Auto-assign public IPv4 **on** |
| public-b | `10.0.2.0/24` (AZ b) | Auto-assign public IPv4 **on** |
| private-a | `10.0.11.0/24` (AZ a) | No public IPs |
| private-b | `10.0.12.0/24` (AZ b) | No public IPs |

> **Why two AZs?** An RDS DB subnet group must span at least two Availability Zones, even for a single-AZ database. That lets you switch to Multi-AZ later. Lab 3's load balancer also needs two public subnets.
>
> **What makes a subnet "public"?** Only its route table. A subnet is public when its route table has `0.0.0.0/0 → Internet Gateway`. Nothing else about the subnet is different.

---

## Part A: Network (console)

### 1. VPC
**VPC → Your VPCs → Create VPC → "VPC only".** Name `movie-rental-vpc`, IPv4 CIDR `10.0.0.0/16`. After it is created: **Actions → Edit VPC settings → Enable DNS hostnames**.

> The console also has a **"VPC and more"** wizard that builds everything at once. Build it by hand this time to see every piece, then compare with the wizard.

### 2. Subnets
**Subnets → Create subnet**, VPC `movie-rental-vpc`. Add all four subnets from the table, with each pair in two different AZs. Then, for **public-a** and **public-b**: **Actions → Edit subnet settings → Enable auto-assign public IPv4 address**.

### 3. Internet Gateway
**Internet gateways → Create** `movie-rental-igw`, then **Actions → Attach to VPC → movie-rental-vpc**.

### 4. Route tables
- **Create** `movie-rental-public-rt` in the VPC.
  - **Routes → Edit routes → Add route:** destination `0.0.0.0/0`, target your Internet Gateway.
  - **Subnet associations →** public-a and public-b.
- **Create** `movie-rental-private-rt`. Leave only the `local` route and associate private-a and private-b.

> The VPC's **main** route table also has only a `local` route. Subnets you don't associate fall back to it, so they are private by default. Making that explicit avoids surprises.

### 5. Security groups

**`movie-rental-web-sg`** (VPC: movie-rental-vpc)

| Type | Port | Source |
|---|---|---|
| HTTP | 80 | 0.0.0.0/0 |
| SSH | 22 | My IP |

**`movie-rental-db-sg`**

| Type | Port | Source |
|---|---|---|
| MySQL/Aurora | 3306 | **`movie-rental-web-sg`** (pick the security group, not a CIDR) |

> A rule whose source is a security group means "any network interface that has that group". New web servers get access to the DB automatically, and nothing else does, even inside the VPC.

## Part B: Database (console)

1. **RDS → Subnet groups → Create DB subnet group:** name `movie-rental-db-subnets`, VPC `movie-rental-vpc`, add **private-a and private-b**.
2. **RDS → Databases → Create database:**
   - Standard create → **MySQL**, version **8.4.x**
   - Template: **Free tier** (or *Dev/Test* → Single-AZ)
   - DB instance identifier `movie-rental-db`; master username `admin`; **self-managed** password. Write the password down.
   - Instance class `db.t4g.micro`; storage 20 GB gp3, **no** storage autoscaling
   - **Connectivity:** *Don't connect to an EC2 compute resource*; VPC `movie-rental-vpc`; subnet group `movie-rental-db-subnets`; **Public access: No**; existing security group **`movie-rental-db-sg`** only (remove `default`)
   - **Additional configuration → Initial database name: `movie_rental`**
   - Backups: 1 day is fine for the lab. Encryption: on (default).
3. Create it, and wait 5–15 minutes for **Available**. Copy the **Endpoint** (for example `movie-rental-db.xxxxxxxx.us-east-1.rds.amazonaws.com`).

## Part C: Web server (console)

Launch an instance as in Lab 1, with these differences:

- **Network settings:** VPC `movie-rental-vpc`, subnet **public-a**, auto-assign public IP *Enable*, existing security group **`movie-rental-web-sg`**.
- **No user data this time.** Install over SSH so you can see each step:

```bash
ssh -i my-key.pem ubuntu@<PUBLIC_IP>

# 1. Can the web tier reach the DB? (tests the route tables and both security groups)
nc -vz <RDS_ENDPOINT> 3306          # "succeeded" = the network is right

# 2. Get the code and install
sudo apt-get update && sudo apt-get install -y git
sudo git clone --depth 1 https://github.com/labs-netdevspances/movie-rental-app.git /opt/movie-rental
sudo DB_MODE=rds DB_HOST=<RDS_ENDPOINT> DB_USER=admin DB_PASSWORD='<master-password>' \
     bash /opt/movie-rental/deploy/aws/scripts/setup-ec2.sh
```

Open `http://<PUBLIC_IP>/`. The same app runs, but the data now lives in RDS.

> **TLS to the database.** In RDS mode the script downloads the Amazon RDS CA bundle and sets `MYSQL_SSL_CA`. The connection is then encrypted, **and** the app checks that it is really talking to your RDS endpoint.

## Part D: Verify the design

```bash
# On the EC2 instance:
mysql -h <RDS_ENDPOINT> -u admin -p --ssl-ca=/opt/movie-rental/rds-ca.pem --ssl-mode=VERIFY_IDENTITY movie_rental \
      -e "SELECT COUNT(*) AS movies FROM movies; SHOW STATUS LIKE 'Ssl_cipher';"
getent hosts <RDS_ENDPOINT>         # a 10.0.11.x / 10.0.12.x address: private!
```

| Test | Expected | Why |
|---|---|---|
| `nc -vz <RDS_ENDPOINT> 3306` **from your laptop** | Fails: the name resolves to a private IP | No public access, private subnet, no IGW route |
| Launch a test EC2 in **public-b** *without* web-sg, then `nc` to the DB | Times out | db-sg only allows members of web-sg |
| Terminate the web server, launch a new one, rerun the setup script | All rentals and users are still there | State lives in RDS, not on the instance |
| Remove the `0.0.0.0/0` route from public-rt | Site and SSH stop working | The route table is what made the subnet public |

## Part E: Same thing with the AWS CLI (infrastructure as a script)

[`scripts/provision-vpc-rds.sh`](scripts/provision-vpc-rds.sh) runs Parts A–C as one script. Read it next to this guide: each block matches one step above.

```bash
git clone https://github.com/labs-netdevspances/movie-rental-app.git && cd movie-rental-app
REPO_URL=https://github.com/labs-netdevspances/movie-rental-app.git KEY_NAME=my-key \
AWS_REGION=us-east-1 bash deploy/aws/scripts/provision-vpc-rds.sh
```

It saves every resource ID in `movie-rental-aws.env`, which [`scripts/teardown.sh`](scripts/teardown.sh) uses to delete everything.

> The CLI version passes the DB password in **user data**. Anyone who can call `ec2:DescribeInstanceAttribute` can read it. That's acceptable in a lab. In production, use **AWS Secrets Manager** (RDS can manage the password for you) and an **IAM instance role**. See the stretch goals.

## Troubleshooting

| Symptom | Check |
|---|---|
| `nc` to RDS times out from EC2 | db-sg inbound source = web-sg? The instance actually has web-sg? RDS in the same VPC? |
| Setup script: "Cannot reach …:3306" | Same as above. The script tests the network before installing. |
| `Access denied for user 'admin'` | Wrong password. Fix it in **RDS → Modify → New master password**. |
| `Unknown database 'movie_rental'` | You skipped "Initial database name". The script runs `flask create-db`, so rerun it. |
| EC2 has no public IP | Auto-assign was off on the subnet. Allocate and associate an **Elastic IP**. |
| `apt-get`/`git clone` hangs on EC2 | The instance is in a private subnet, or public-rt has no IGW route |

## Cleanup

Delete in this order, because dependencies block deletes:

1. Terminate the EC2 instance(s).
2. Delete the RDS instance: uncheck *final snapshot*, check *delete automated backups*. Wait until it's gone.
3. Delete the DB subnet group.
4. Delete `movie-rental-db-sg`, then `movie-rental-web-sg`.
5. Delete the VPC. This also removes its subnets, route tables and the attached IGW.

Or, if you used the script: `bash deploy/aws/scripts/teardown.sh ./movie-rental-aws.env`

## Discussion questions

1. The RDS instance is in private subnets with no route to the internet. How does it get patched by AWS?
2. The web server is still a single instance. What fails if AZ a goes down? What would you add?
3. Production designs often put the **web servers in private subnets too**, behind a load balancer. How would they reach the internet for `apt-get`? (Think NAT Gateway, and what it costs.)
4. Why is "source = web-sg" better than "source = 10.0.1.0/24" for the DB rule?
5. Security groups are *stateful*, network ACLs are *stateless*. What would you need to add if you locked this down with NACLs?

## Stretch goals

- Turn on **Multi-AZ** for RDS, then **Reboot with failover**. How long is the site affected?
- Create a manual **snapshot**, restore it to a new instance, and point the app at it (`MYSQL_HOST` in `/opt/movie-rental/.env`, then `sudo systemctl restart movie-rental`).
- Store the DB password in **Secrets Manager** and give the instance an IAM role that can read only that secret.
- Use **Session Manager** instead of SSH, and remove port 22 from web-sg entirely.
- Rewrite `provision-vpc-rds.sh` as **CloudFormation** or **Terraform**.
