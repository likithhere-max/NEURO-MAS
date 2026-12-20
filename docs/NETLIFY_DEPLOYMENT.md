# Netlify deployment (frontend)

Status: **prepared, not deployed, not tested on Netlify.** Do not start until you approve. The same build was tested locally
with `NETLIFY=true` (build checks on) and with the security policy on (see `DEPLOYMENT_TEST_REPORT.md`).

## What is already in the repository
* `frontend/netlify.toml`: build command `npm run build`, Node 22, the Next.js plugin, long cache for `/_next/static/*`,
  `X-Robots-Tag: noindex, nofollow` (the site is not for search engines).
* `frontend/next.config.js`: security headers, and a **build guard** that stops the build when the API address is missing, not
  `https`, points at this computer, does not end in `/api/v1`, or when a secret-looking `NEXT_PUBLIC_*` variable exists.
* No backend secret is read anywhere in the frontend. The only variable is public: `NEXT_PUBLIC_API_BASE_URL`.

## Steps (after you approve)
1. Netlify > Add new site > Import an existing project > pick the GitHub repository and the branch you approve.
2. Build settings: **Base directory** `frontend`; **Build command** `npm run build`; **Publish directory** leave to the plugin
   (the repository file sets it). If Netlify shows the repository's `netlify.toml`, keep its values.
3. Site configuration > Environment variables > add **one** variable:
   * `NEXT_PUBLIC_API_BASE_URL` = `https://<your-render-service>.onrender.com/api/v1` (no trailing slash; exactly this ending).
   * Scope: Builds. Do **not** add any other variable. Never put a key, password or invite code in a variable that starts with `NEXT_PUBLIC_`.
4. Deploy. The variable is baked in at build time: if you change it later, trigger a new deploy.
5. Copy the final site address (for example `https://your-site.netlify.app`) into Render as `CORS_ORIGINS` and `FRONTEND_URL`
   (see `RENDER_DEPLOYMENT.md`) and into Supabase > Authentication > URL Configuration (see `SUPABASE_PRODUCTION_CHECKLIST.md`).
6. Optional deploy previews: in Netlify keep previews off for now. If you want them, set the anchored `CORS_ORIGIN_REGEX`
   on Render for this site only (example in `render.yaml`). Previews will also need their address in Supabase redirect URLs.
7. Custom domain, if any: add it in Netlify, then update the three places in step 5.

## Check after deploying
* Open the site, open the browser developer tools, Network tab: every request goes to your Render address, none to `localhost`.
* The response headers of the home page include `content-security-policy` and `strict-transport-security`.
* Sign in with a **fictional** test account you created for this (not an old test account). Run one symptom assessment.
* Nothing about the Console shows "Refused to ..." (a blocked request means the policy needs an update).
* Run `python backend/scripts/verify_deployment.py https://<api> --commit <SHA> --origin https://<site>`.

## If the build fails
The message names the problem (for example "NEXT_PUBLIC_API_BASE_URL must start with https://"). Fix the variable and redeploy.
A failed build never replaces the working site.

## Roll back
Netlify > Deploys > pick the last good deploy > Publish deploy. See `ROLLBACK_PLAN.md`.
