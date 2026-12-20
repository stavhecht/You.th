# The site on Amplify Hosting, built from the repository (amplify.yml). The
# browser calls API Gateway directly for the API (VITE_API_BASE); the rewrites
# below proxy only what article documents and crawlers reach by the site's own
# paths, where the visitor's address does not matter.
#
# Lost from the compose deployment's Caddy: link-preview bots on /a/<slug> are
# not routed to /api/share/<slug> (Amplify cannot match a User-Agent), so shared
# links preview with the site's generic title.

locals {
  api_url = aws_apigatewayv2_api.api.api_endpoint
  security_headers = {
    "Strict-Transport-Security" = "max-age=31536000"
    "X-Content-Type-Options"    = "nosniff"
    "X-Frame-Options"           = "DENY"
    "Referrer-Policy"           = "strict-origin-when-cross-origin"
    "Permissions-Policy"        = "camera=(), microphone=(), geolocation=(), interest-cohort=()"
    # ops/Caddyfile's policy, with the API's origin added to connect-src.
    "Content-Security-Policy" = join("; ", [
      "default-src 'self'",
      "script-src 'self' https://accounts.google.com/gsi/client",
      "style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style",
      "connect-src 'self' ${local.api_url} https://accounts.google.com/gsi/",
      "img-src 'self' data: https://i.ytimg.com",
      "frame-src https://www.youtube-nocookie.com https://accounts.google.com/gsi/",
      "object-src 'none'",
      "base-uri 'self'",
      "form-action 'self'",
      "frame-ancestors 'none'",
    ])
  }
}

resource "aws_amplify_app" "site" {
  name         = var.name
  repository   = var.github_repository
  access_token = var.github_access_token
  platform     = "WEB"

  environment_variables = {
    AMPLIFY_MONOREPO_APP_ROOT = "frontend"
    VITE_API_BASE             = "${local.api_url}/api"
  }

  custom_headers = yamlencode({
    customHeaders = [{
      pattern = "**"
      headers = [for key, value in local.security_headers : { key = key, value = value }]
    }]
  })

  custom_rule {
    source = "/api/media/<*>"
    target = "${local.api_url}/api/media/<*>"
    status = "200"
  }
  custom_rule {
    source = "/api/share/<*>"
    target = "${local.api_url}/api/share/<*>"
    status = "200"
  }
  custom_rule {
    source = "/sitemap.xml"
    target = "${local.api_url}/api/sitemap.xml"
    status = "200"
  }
  custom_rule {
    source = "/robots.txt"
    target = "${local.api_url}/api/robots.txt"
    status = "200"
  }
  # The SPA: every path that is not a file serves index.html.
  custom_rule {
    source = "</^[^.]+$|\\.(?!(css|gif|ico|jpg|jpeg|js|png|txt|svg|woff|woff2|ttf|map|json|webp|xml|webmanifest)$)([^.]+$)/>"
    target = "/index.html"
    status = "200"
  }
}

resource "aws_amplify_branch" "site" {
  app_id            = aws_amplify_app.site.id
  branch_name       = var.amplify_branch
  stage             = "PRODUCTION"
  enable_auto_build = true
}
