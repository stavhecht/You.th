# Serverless deployment (Terraform)

The whole app on AWS without a server to keep running. It is the "3b" option: Lambda, Amplify, RDS, ECS on demand, and EventBridge Scheduler. **Nothing here has been applied to a real account yet.** `terraform validate` passes, and the app's side is tested against stubs (`backend/tests/unit/test_serverless.py`, `backend/tests/db/test_shared_throttle.py`). On 2026-12-25 the built images also ran locally: `scripts.migrate`, `scripts.seed_admin` and the worker against a fresh Postgres, and the API and the tick in AWS's Lambda emulator. The first deployment is where AWS answers for real for the first time.

## What runs where

| Part | Service | Notes |
|---|---|---|
| Site | Amplify Hosting, built from `amplify.yml` | Security headers from `ops/Caddyfile`, set as Amplify custom headers |
| API | Lambda (container image, arm64) through Mangum, behind an API Gateway HTTP API | The browser calls the API Gateway URL directly (`VITE_API_BASE`) |
| Worker | ECS Fargate task, `runner --drain` | Started when work is queued; exits when the queue is empty |
| Database | RDS PostgreSQL 16 (db.t4g.micro), pgvector | 7 days of automated backups replace `ops/backup.sh` |
| Schedules | EventBridge Scheduler | A tick every 5 minutes, weekly research, optional contact pruning |
| Models | Bedrock: Claude Sonnet 5.5 (articles), Haiku 5.5 (labelling calls), Titan Text Embeddings v2 | No local model |
| Egress | One NAT instance (fck-nat, t4g.nano) | For PubMed, YouTube, Gmail SMTP and Google sign-in |

### Why the browser calls API Gateway directly

The rate limits on login, signup, contact and forgot-password count each visitor's IP address. A request proxied through Amplify reaches the API from Amplify's own address, so every visitor would share one budget. Called directly, the Lambda sees API Gateway's `sourceIp`, which a client cannot forge.

Amplify still proxies four paths: `/api/media/*`, `/api/share/*`, `/sitemap.xml` and `/robots.txt`. Article documents and crawlers use the site's own URLs for these, and none of them is rate-limited.

**Lost compared with Caddy:** link-preview bots opening `/a/<slug>` are not sent to the share page, because Amplify cannot match on User-Agent. Shared links preview with the site's generic title.

## Deploying

You need the AWS CLI with credentials, Docker with buildx, and Terraform 1.6 or later.

1. **Enable the models in Bedrock** (console → Bedrock → Model access) in your region: Claude Sonnet 5.5, Claude Haiku 5.5 and Titan Text Embeddings v2. Claude is billed through AWS Marketplace.
2. **Create the image repositories:**
   ```bash
   cd infra/terraform
   cp terraform.tfvars.example terraform.tfvars   # fill it in
   terraform init
   terraform apply -target=aws_ecr_repository.app -target=aws_ecr_repository.ops
   ```
3. **Push the images:** `infra/push-images.sh`. It prints the tag.
4. **Create everything else:** `terraform apply -var image_tag=<tag>`.
5. **Migrate the database:** run `terraform output -raw ops_run_command`. That command runs the ops task, whose default command is `scripts.migrate`. Read its log in CloudWatch under `/ecs/youth`.
6. **Create the first reviewer:**
   1. Run the same command with `--overrides` for `scripts.seed_admin ... --random-password`; the exact form is in `outputs.tf`.
   2. Open the desk's "Forgot your password", which emails a link to set the password. This needs `SMTP_USER` and `SMTP_PASSWORD` in `secrets`.
7. **Re-embed the source cache:** a fresh database has none to re-embed. Moving an existing one from Ollama to Titan needs `scripts.reembed_sources --apply` on the ops task, then the retrieval suite to measure quality.

To deploy a new version, run `infra/push-images.sh` and then `terraform apply -var image_tag=<new tag>`. Amplify rebuilds the site on every push to `amplify_branch`.

## Monthly cost

Estimated for us-east-1, low traffic, and 6 to 10 articles a week. Not measured.

| | ≈ $/month |
|---|---|
| RDS db.t4g.micro + 20 GB | 14 |
| NAT instance (t4g.nano) + its public IP | 7 |
| Claude on Bedrock (~$0.30 an article) + Haiku labelling | 8–14 |
| Fargate worker (~20 min an article) | 1–2 |
| Lambda, API Gateway, Scheduler, Amplify | 0–3 |
| Secrets Manager, CloudWatch logs | 1–2 |
| **Total** | **≈ 31–42** |

## Known limits

- **Drawing a picture at the review desk stops at 25 seconds** (`DRAW_SECONDS` in `api/console/review.py`), because the API Lambda is stopped at 29. The reviewer is told it took too long. The worker has no such limit.
- **An uploaded file must be under about 4.5 MB**, Lambda's 6 MB request limit after encoding. The desk scales a larger photo down before sending it (`frontend/src/lib/shrinkImage.ts`); a larger GIF is refused by AWS.
- **One NAT instance.** If it stops, the API and the worker lose the internet. `network.tf` says how to switch to a NAT Gateway (about $30 a month more).
- **Lambda gets its secrets as environment variables.** The ECS tasks read them from Secrets Manager. See the note in `settings.tf`.
- **The API Lambda holds one database connection per request, with no pool.** `api_reserved_concurrency` (10) caps it below db.t4g.micro's connection limit.
- **The tick sets how long some work waits.** Work a reviewer queues starts the worker at once. A retry whose backoff has passed, or a run stranded by a stopped task, waits for the next tick. So does work queued in the half minute a worker that found nothing left is shutting down: ECS still lists it as running, so no second one starts (`serverless/launch.py`). A draft can start up to 5 minutes late that way; nothing is lost.
- **Model IDs and IAM actions for Claude in Bedrock** come from Anthropic's Bedrock documentation (`bedrock-mantle:CreateInference`, `anthropic.claude-*`). They have not been checked against an account.
