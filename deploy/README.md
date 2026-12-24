# Putting the demo on AWS

The [live demo](https://ubyzut2sh2c3kslsv3ww6uzkx40pycol.lambda-url.us-east-2.on.aws) runs from these files. The Deploy workflow only runs when someone starts it by hand, and only from `main`.

| File | What it is |
| --- | --- |
| `account.yaml` | Created once by Noah: permissions, image storage, log, cost alert |
| `app.yaml` | The function and its public address. The Deploy workflow manages it. |
| `start.py` | Loads secrets on AWS, then starts the tool server and the page |
| `check_image.py` | Runs the image in AWS's own Lambda emulator. CI does this on each pull request. |

## Before you start

**The Claude API key has a monthly spending limit** in the Claude Console. That limit is the real protection, because the AWS alert doesn't cover Claude's cost.

## Set up once, about 30 minutes

1. **AWS account.** Use [Sign up for AWS (advanced)](https://docs.aws.amazon.com/accounts/latest/reference/getting-started.html), which asks for a card, and choose the **Free** plan. These steps are written for that one. The newer sign-up with Google or GitHub [picks the region for you and limits permissions and services](https://docs.aws.amazon.com/accounts/latest/reference/sign-up-for-aws.html), and nobody has tried this setup there. Then turn on two-step sign-in for the main login, and use one region for everything. The live demo uses `us-east-2`.

   The free plan ends after six months or when the credits run out, whichever is first, and AWS closes the account. Upgrade before then to keep the demo up. AWS keeps the data for 90 days after that.
2. **Database.** Create a free Postgres at [Neon](https://neon.com). Name the database `invoices`, not anything ending in `_test`, because the tests empty those. Then, on your own computer, put these in `.env`:
   - `ADMIN_DATABASE_URL`: the address Neon gives you, without `-pooler` in it.
   - `DATABASE_URL`: the same address with the user changed to `invoice_app` and a new password from `openssl rand -hex 24`.

   Then run these from the repository's folder, and change `.env` back to the local addresses afterwards:

   ```sh
   uv run --env-file .env invoice-agent setup-db
   uv run --env-file .env invoice-agent load-demo
   ```

   `load-demo` adds the made-up company behind the sample invoices. It refuses a database that already has records. To load the samples again later, make a new database.
3. **Permissions.** In the AWS console, open CloudFormation, create a stack named `invoice-agent-account`, and upload `account.yaml`. Enter your email for the cost alert, and tick the box that allows IAM resources with custom names. When it finishes, open **Outputs** and copy `DeployRoleArn`.
4. **Secrets.** In AWS Systems Manager, open Parameter Store. Create each of these as a **SecureString** with the default key:
   - `/invoice-agent/DATABASE_URL`: the `invoice_app` address from step 2, never the owner's.
   - `/invoice-agent/ANTHROPIC_API_KEY`
   - `/invoice-agent/INTAKE_TOKEN`, `/invoice-agent/MATCHER_TOKEN` and `/invoice-agent/GATE_TOKEN`: a different value for each, from `openssl rand -hex 32`.

   The last part of each name becomes the setting's name inside the app.
5. **GitHub.** Under Settings, Secrets and variables, Actions, **Variables**, add `AWS_DEPLOY_ROLE` (from step 3) and `AWS_REGION`.

## Deploy

Open **Actions**, choose **Deploy**, then **Run workflow**. The run's summary shows the public address.

**Uploads start turned off,** so nobody can spend your Claude credit. To turn them on, run Deploy again with a daily limit, such as 10. Every deploy uses the number you enter, so enter it each time.

- **Go back to an earlier version:** the last three images are kept. Run this with the older commit's full id:
  `aws cloudformation deploy --stack-name invoice-agent-app --template-file deploy/app.yaml --parameter-overrides ImageUri=ACCOUNT.dkr.ecr.REGION.amazonaws.com/invoice-agent:COMMIT`
- **Close uploads right away:** run Deploy with a daily limit of 0.
- **After changing a secret:** run Deploy from a newer commit or with a different daily limit. A running copy keeps the old value until it restarts.
- **See what went wrong:** CloudWatch, Log groups, `/aws/lambda/invoice-agent`.
- **Remove everything:** delete the stack `invoice-agent-app`, then `invoice-agent-account`, then the parameters.

## What it costs

- **AWS:** probably under $1 a month at demo traffic. Lambda has a monthly free allowance and nothing runs while idle. Stored images are the main cost.
- **Claude:** nothing while uploads are off. The daily limit covers all visitors together. The held-out run cost $0.0027 per invoice, so 10 a day is about $1 a month. The Console spending limit is the maximum.
