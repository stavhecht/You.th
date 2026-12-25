variable "region" {
  description = "AWS region for everything. Bedrock must offer Claude and Titan v2 there."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "youth"
}

variable "image_tag" {
  description = "Tag of the app and ops images in ECR (infra/push-images.sh prints it)."
  type        = string
}

variable "github_repository" {
  description = "The repository Amplify builds the site from, e.g. https://github.com/<owner>/You.th."
  type        = string
}

variable "github_access_token" {
  description = "A GitHub token Amplify uses to read the repository and add its webhook."
  type        = string
  sensitive   = true
}

variable "amplify_branch" {
  description = "The branch Amplify builds and serves. It must contain amplify.yml."
  type        = string
  default     = "main"
}

variable "site_url" {
  description = "The site's public https URL. Empty means Amplify's default domain."
  type        = string
  default     = ""
}

variable "contact_notify_to" {
  description = "Where each contact message is emailed (CONTACT_NOTIFY_TO)."
  type        = string
}

variable "settings" {
  description = "More app settings, by env name (e.g. IMAGE_PROVIDER = \"none\")."
  type        = map(string)
  default     = {}
}

variable "secrets" {
  description = "Secret app settings by env name: SMTP_USER, SMTP_PASSWORD, PUBMED_API_KEY, YOUTUBE_API_KEY, BRAVE_SEARCH_API_KEY, OPENALEX_API_KEY, NEWS_API_KEY, CURRENTS_API_KEY, IMAGE_GEN_KEY, GOOGLE_CLIENT_ID."
  type        = map(string)
  default     = {}
  sensitive   = true
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "api_reserved_concurrency" {
  description = "Most API Lambdas running at once. Each holds a database connection while it runs; db.t4g.micro allows about 80."
  type        = number
  default     = 10
}

variable "tick_minutes" {
  description = "How often the tick queues due collection runs and starts the worker for waiting work."
  type        = number
  default     = 5
}

variable "contact_retention_days" {
  description = "Delete contact messages older than this, weekly. Null schedules nothing; set it to the period the privacy page states."
  type        = number
  default     = null
}

variable "worker_cpu" {
  description = "Worker task CPU units (1024 = 1 vCPU)."
  type        = number
  default     = 1024
}

variable "worker_memory" {
  description = "Worker task memory in MiB."
  type        = number
  default     = 2048
}

variable "log_retention_days" {
  description = "CloudWatch log retention. Logs hold visitor IP addresses; match the privacy page."
  type        = number
  default     = 30
}
