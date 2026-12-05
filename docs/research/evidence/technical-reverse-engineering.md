# Technical reverse-engineering supplement (2026-12-05)

Scope: public pages only, read-only. Method: one chrome-devtools tab (closed at end), `evaluate_script` for document-level facts (framework globals, script hosts, custom elements, headings, fonts), `list_network_requests` (XHR/fetch URLs only; no headers, cookies or bodies were read). REA was loaded but no REA session was opened: its page tool (`inspect_web_page`) needs a CDP endpoint/target id that this setup does not expose, so the DOM/network probes above were used instead. Nothing was downloaded or copied into the repo.

Labels: **[obs]** observed directly, **[inf]** inferred from observation.

## 1. AWS Transform (https://aws.amazon.com/transform/)
- Framework/build: AWS's in-house marketing CMS, not a public SPA framework. jQuery global present; scripts from `a0.awsstatic.com`, `d0.m.awsstatic.com`, `cx0.m.awsstatic.com`, `prod.pa.cdn.uis.awsstatic.com` [obs]. Server-rendered HTML (~5.9k chars of text in the initial DOM) with client-side hydration of widgets [inf].
- CDN: CloudFront-backed `*.awsstatic.com` [inf from host naming].
- Third parties / telemetry: Adobe Target (`amazonwebservicesinc.tt.omtrdc.net/rest/v1/delivery`), AWS first-party telemetry (`d2c.aws.amazon.com/csds/collector/v1/events/batch`, `/csds/v2/metrics`), "Shortbread" cookie-consent logger (`prod.log.shortbread.aws.dev/1x1.png`, `api.prod.tools.shortbread.aws.dev`), `clrt.ai` beacon, marketing personalization `global.api.prod.amfy.marketing.aws.dev/v1/fmg` [obs].
- Chat: `chat.us-east-1.prod.mrc-sunrise.marketing.aws.dev` + `loader...mrc-sunrise` (sales/AI chat widget) and `widget.external.ignite.marketing.aws.dev` [obs].
- Video: YouTube embeds through `youtube-nocookie.com` [obs].
- Public API: `GET /api/dirs/items/search?item.directoryId=...&item.locale=en_US&sort_by=...&size=N`, a generic content-directory search that feeds the cards ("What's new", events) [obs URL; response shape not inspected].
- UI/IA: hero ("Accelerate enterprise modernization with agentic AI") → event banner → "Capabilities for every stage of your journey" → Benefits → "Impact by the numbers" (metric tiles) → What's new → Latest innovations → video section → "Choose your starting point" (routing cards by workload). Warm off-white background, display face "Ember Modern Display" [obs]. Heavy icon use (124 inline SVGs).
- The actual product runs in the AWS console (`<region>.console.aws.amazon.com/transform/home`), separate from marketing [obs: URL exists; not inspected].

## 2. GitHub Copilot (https://github.com/features/copilot)
- Framework/build: GitHub's Rails app with Turbo (`Turbo` global) plus React islands mounted by custom elements `react-partial` / `react-app`; Catalyst-style web components (`tool-tip`, `global-banner`, `notification-shelf-watcher`) [obs]. Bundles `core-*.js`, `marketing-*.js`, `landing-pages-*.js` from `github.githubassets.com` (content-hashed) [obs]. Server-rendered [obs].
- Third parties: Datadog RUM (`DD_RUM`), Microsoft analytics web component (`microsoft-analytics`), GHCC consent element (`ghcc-consent`) [obs]. Self-hosted video (3 `<video>` elements) [obs].
- Public endpoint: `GET /in-product-messaging/copilot-budget-request-banner?page_path=...` (HTML fragment for a contextual banner) [obs].
- UI/IA: dark theme (#0d1117), Mona Sans variable font. Sections: hero → "Work with Copilot from task to merge" → "Use the right model for each task" (model picker story) → "Extend Copilot" → pricing plans → FAQ in tabs (General / Plans & pricing) [obs].

## 3. Devin (https://devin.ai)
- Framework/build: Next.js App Router with React Server Components (`self.__next_f`, `next-route-announcer`, `?_rsc=` prefetches for /demo, /bots, /customers, /pricing, /blog) [obs]. Likely Vercel [inf].
- Third parties: Google Tag Manager/GA4 + Google Ads, LinkedIn Insight, Meta pixel, Reddit pixel, X/Twitter ads, Bing UET, Unify intent (`tag.unifyintent.com`, `api.unifyintent.com/analytics/v1/page`), `cr-relay.com` [obs]. Heavy B2B intent/ad stack; no visible chat widget.
- UI/IA: font "skandia"; headings: hero "your team's autonomous software engineer" → "Devin Bots" (scheduled/background agents) → "From problem to merged PR" → integrations ("Connect once, deliver repeatedly") → "Recently shipped" → "Enterprise security with fine-grained controls". Nav: Customers, Pricing, Blog, Get a demo, Log in, Get started [obs].

## 4. OpenHands (https://www.openhands.dev)
- Framework/build: React Router v7 framework mode (`__reactRouterContext`), SSR with hydration (a React #418 hydration-mismatch error appeared in console) [obs]. Hosted on Vercel (`/_vercel/insights/view`) [obs].
- Third parties: PostHog via first-party reverse proxy `z.openhands.dev` (`/e/`, `/flags/` feature flags, `/api/surveys/`) [obs]; GTM/GA4, LinkedIn, X, Reddit pixels; Reo.dev and Apollo intent tracking; HubSpot forms (CSP allows hubspot) [obs]. Strict CSP header in place [obs].
- Public API: `GET https://api.github.com/repos/OpenHands/OpenHands` (live star count on the page) [obs].
- UI/IA: dark (#101010), Söhne font. Product nav: Agent Canvas, Cloud, Agent Control Plane, SDK, Enterprise; Docs, Benchmarks, Trust Center. Narrative: "open platform" → "From signal to shipped change" → integrations → "Your agents. Your models. Your runtime." → "Start on your laptop. Scale to the cloud." → "Control how agents operate in production" → FAQ → "Open source at the core" [obs].

## 5. CAST Highlight (https://www.castsoftware.com/highlight)
- Framework/build: HubSpot CMS (`meta generator=HubSpot`, `/hubfs/hub_generated/template_assets/`, `/_hcms/`), jQuery 3.6.1, Font Awesome Pro kit [obs]. Fully server-rendered.
- Third parties: HubSpot analytics, cookie banner, CTAs (`cta-service-cms2.hubspot.com`), HubSpot forms (`/_hcms/forms/embed/v3/form/<portal>/<guid>/json` returns form definition JSON), GA/gtag [obs].
- UI/IA: white, system font stack. Hero "Take command of your software portfolio" then outcome blocks: Reveal reality / Govern with foresight / Cut tech debt / Speed AI adoption / Clear pathways to cloud / Close open source gaps / "brief your board"; "Ask CAST with your AI assistant" (MCP/assistant angle); "I want to..." intent router; "risk-free discovery" form [obs]. Mega-menu: Highlight, Imaging, Gatekeeper, SBOM Manager, Services; use cases incl. Modernization, Technical debt, Tech due diligence [obs].

## 6. Starko (https://starko.one, /how-it-works)
- Framework/build: Next.js App Router + RSC (`__next_f`, `/_next/static/immutable/chunks/`, `?_rsc=` prefetch) on Vercel (`/_vercel/insights/view`) [obs]. Geist font, Tailwind-style `lab()` color tokens [obs/inf].
- Third parties: GA4/Google Ads, Meta pixel, Apollo intent, Cal.com booking embed [obs]. Own chat widget `<starko-widget>` loaded from `chat.starko.one` (dogfooding their product) [obs].
- Public (anonymous widget) API on `v2.starko.one/api/v1/`: `GET workspace`, `GET user`, `GET chat`, `POST tracking` [obs URLs; bodies not read]. Infers a REST API, widget bootstraps workspace config then an anonymous visitor identity [inf].
- Product surface from link map: improvements, session-replay, error-tracking, ticketing, SLA, workflows, sandboxes, pull-requests, knowledge, skills, procedures, widget, CRM, enrichment, analytics, command-l, Slack, MCP [obs].
- How-it-works page structure (17 sections): visitor stuck → widget records session → AI answers first and hands over → replay analysis → only confident friction becomes a ticket, duplicates merge → "Nothing gets built until someone accepts it" → coding agent reproduces before changing code → reviewer agent + CI + team → "you read the proof and press merge" → explicit "What Starko will not do on its own" → FAQ [obs]. Home: four-stage loop Collect / Recommend / Build / Verify, "evidence on every pull request", "see what ships and what it cost" [obs].

## 7. DeepWiki (https://deepwiki.com/fastapi/fastapi)
- Framework/build: Next.js App Router + RSC, Geist font; Hotjar session analytics [obs]. Each wiki page is its own route (`/fastapi/fastapi/2.3-request-processing-pipeline`) and the sidebar prefetches all pages via `?_rsc=` [obs]. Calls public `api.github.com/repos/<owner>/<repo>/readme` [obs].
- Wiki structure: hierarchical numbered pages (1, 1.1, 1.2, 2, 2.1 ... ~60 links) such as Overview → Getting Started → Core Framework Architecture → Routing, DI, Request pipeline, Responses, OpenAPI, Pydantic, Middleware → Advanced. Overview page sections: What it is, Design philosophy, Key features, Real-world usage, Core dependencies, High-level architecture, Public API surface (primary symbols), Installation, Request processing flow, Concepts; right-hand "On this page" TOC [obs].
- Header metadata: "Last indexed: <date> (<short commit sha>)" linked to the GitHub commit [obs].
- Citations: a collapsible `<details>` "Relevant source files" list at the top of each page; inline "Sources:" lines under sections with links to `github.com/<repo>/blob/<pinned sha>/<path>#L30-L34` (line ranges, pinned to the indexed commit) [obs; 26 line-anchored links on the overview].
- Diagrams: Mermaid rendered client-side to SVG (`id=mermaid-*`, `aria-roledescription=flowchart-v2`, 13 nodes on overview), with Zoom in / Zoom out controls [obs].
- Interactions: "Edit Wiki", "Share", dark-mode toggle, copy-link-to-header on every heading, ask box (textarea) for Q&A, upsell "Index your code with Devin" [obs].

## UX and technical patterns for our platform
1. **Stack choice is mainstream:** the newest agentic products (Devin, Starko, DeepWiki) all use Next.js App Router + RSC on Vercel-style hosting; OpenHands uses React Router v7 SSR. A React SSR framework with route prefetch is the norm; nothing exotic is needed.
2. **Product analytics via first-party proxy** (OpenHands proxies PostHog through its own subdomain, including feature flags and surveys). We should do the same for flags and funnels, and keep ad/intent pixels off the logged-in app.
3. **Commit-pinned evidence everywhere:** every generated assessment page should show "analysed at commit X on date Y" and cite source with links pinned to that SHA and line ranges, plus a collapsible "files used" list per page. This is the single most reusable DeepWiki pattern.
4. **Numbered, hierarchical generated docs** (1, 1.1, 2.3 ...) with a persistent left tree, right-side "on this page" TOC, copyable heading anchors, and an ask box grounded in the same index.
5. **Diagrams as text (Mermaid) rendered client-side** with zoom controls, so diagrams are diffable, regenerable and citable; offer architecture flowcharts first, sequence diagrams for request flows.
6. **An explicit human-gated loop told as stages** (Starko: Collect, Recommend, Build, Verify; "nothing built until accepted"; "human at the merge button"; a section stating what the agent will not do on its own). Mirror this for modernization: Discover, Assess, Plan, Transform, Verify, with approval gates and a published "will never do autonomously" list.
7. **Proof attached to every change:** reproduce before fix, reviewer agent + CI, evidence bundle on the PR, and a per-run cost readout ("see what ships and what it cost").
8. **Outcome-first marketing IA** (CAST, AWS): outcome tiles (tech debt, cloud readiness, OSS risk, board brief), an "I want to..." intent router, and "choose your starting point" by workload. Useful for our landing page and for onboarding wizards.
9. **Embedded dogfood widget + booking:** Starko runs its own widget on its site and uses Cal.com for demos; a lightweight widget with REST bootstrap (`workspace`, anonymous `user`, `chat`, `tracking`) is a reasonable shape for our in-app help/feedback.
10. **Live public proof points:** OpenHands pulls GitHub stars at runtime, DeepWiki reads the README from the GitHub API; consider public, unauthenticated read endpoints (status, sample report) to show real output without sign-up.
11. **Security posture signals:** strict CSP (OpenHands), consent managers on every enterprise site, dedicated Trust Center links; ship CSP and a trust page from day one.
