# References

Every external source the roadmap documents rely on. All were read, or an attempt was made, on **19 December 2026** by the research for this roadmap, through vendor documentation, pricing pages, OpenAPI specs, licence files, package registries and source code. Pages that could not be fetched are marked below.

Some pages were read through a summarising fetcher; the YouTube quota and X pricing figures were also checked against the raw page text. A link here is a source, not an endorsement.

## Project sources

- Repository: <https://github.com/hamzahamidi/social-planner-skill>
- Releases: <https://github.com/hamzahamidi/social-planner-skill/releases>
- PR #3, Story field reports: <https://github.com/hamzahamidi/social-planner-skill/pull/3>
- Volume rules design: `docs/superpowers/specs/2026-12-19-volume-rules-design.md`, uncommitted in the `feat/volume-ramp` worktree
- Volume rules plan: `docs/superpowers/plans/2026-12-19-volume-rules.md`, same worktree
- Platform notes: [`docs/platform-notes.md`](../../docs/platform-notes.md)
- Reproduction tests: [`tests/test_repro_audit.py`](../../tests/test_repro_audit.py)
- Field evidence: session hand-over notes of 13 to 16 December 2026 (not in the repository; summarised in the audit)

## Standards and runtime

- Python `zoneinfo` data sources: <https://docs.python.org/3/library/zoneinfo.html#data-sources>
- Meta Graph API error handling: <https://developers.facebook.com/docs/graph-api/guides/error-handling>
- X video length without Premium: <https://help.x.com/en/using-x/premium-longer-videos>
- RFC 5545 iCalendar: <https://www.rfc-editor.org/rfc/rfc5545>

## Research sources by topic

### Agent hosts and standards

- <https://agentskills.io/specification>
- <https://code.claude.com/docs/en/plugins-reference>
- <https://code.claude.com/docs/en/plugins/marketplace-reference>
- <https://code.claude.com/docs/en/skills>
- <https://developers.openai.com/codex/skills>
- <https://developers.openai.com/plugins/build/plugins>
- <https://github.com/agentskills/agentskills/tree/main/skills-ref>
- <https://learn.chatgpt.com/docs/build-plugins>
- <https://learn.chatgpt.com/docs/build-skills>
- <https://learn.chatgpt.com/docs/extend/mcp?surface=cli>
- <https://modelcontextprotocol.io/docs/learn/architecture>

### Meta

- <https://developers.facebook.com/docs/instagram-platform/content-publishing>
- <https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit>
- <https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media>
- <https://developers.facebook.com/docs/video-api/guides/reels-publishing>

### YouTube and Google

- <https://developers.google.com/youtube/v3/determine_quota_cost>
- <https://developers.google.com/youtube/v3/docs/videos>
- <https://developers.google.com/youtube/v3/getting-started>
- <https://support.google.com/youtube/answer/15424877?hl=en>

### X

- <https://docs.x.com/fundamentals/counting-characters>
- <https://docs.x.com/x-api/fundamentals/rate-limits>
- <https://docs.x.com/x-api/getting-started/about-x-api>
- <https://docs.x.com/x-api/getting-started/pricing>
- <https://docs.x.com/x-api/media/quickstart/best-practices>

### Buffer

- <https://buffer.com/mcp>
- <https://buffer.com/pricing>
- <https://buffer.com/security>
- <https://developers.buffer.com>
- <https://developers.buffer.com/guides/api-limits.html>
- <https://developers.buffer.com/guides/authentication.html>
- <https://developers.buffer.com/guides/cli.html>
- <https://developers.buffer.com/guides/error-handling.html>
- <https://developers.buffer.com/guides/hosting-media.html>
- <https://developers.buffer.com/guides/integrations.html>
- <https://developers.buffer.com/guides/integrations/mcp.html>
- <https://developers.buffer.com/guides/post-metrics.html>
- <https://developers.buffer.com/guides/posts-and-scheduling.html>
- <https://registry.npmjs.org/@bufferapp%2Fcli>
- <https://support.buffer.com/articles/enabling-email-notifications-in-buffer-kuKhKBU7c3.md>
- <https://support.buffer.com/articles/sharing-videos-through-buffer-LOe2p2rnAI.md>

### Metricool

- <https://app.metricool.com/resources/apidocs/index.html>
- <https://github.com/metricool>
- <https://github.com/metricool/mcp-metricool> (returned 404; cited only to show the MCP source is not public)
- <https://help.metricool.com/basic-guide-for-api-integration-r97af.md>
- <https://help.metricool.com/common-questions-and-errors-when-using-the-api-8x9nq.md>
- <https://help.metricool.com/en/article/how-to-connect-metricools-mcp-with-claude-0l84v/>
- <https://help.metricool.com/mcp-limits-and-plan-requirements-h72jg.md>
- <https://help.metricool.com/mcp-vs-api-access-what-is-the-difference-5y3ib.md>
- <https://help.metricool.com/publishing-requirements-for-images-and-videos-from-metricool-vfc8n.md>
- <https://help.metricool.com/scheduling-and-posting-options-by-social-network-cwmb3>
- <https://help.metricool.com/types-of-notifications-in-metricool-ynqf8.md>
- <https://help.metricool.com/why-does-my-post-appear-as-sent-in-metricool-and-not-auto-published-467xf.md>
- <https://metricool.com/metricool-mcp/>
- <https://metricool.com/pricing/>
- <https://pypi.org/project/mcp-metricool/>

### Postiz

- <https://docs.postiz.com/cloud/limits.md>
- <https://docs.postiz.com/cloud/plans>
- <https://docs.postiz.com/cloud/plans.md>
- <https://docs.postiz.com/general/agents.md>
- <https://docs.postiz.com/general/analytics.md>
- <https://docs.postiz.com/general/approvals.md>
- <https://docs.postiz.com/general/automations/webhooks.md>
- <https://docs.postiz.com/general/channels/connect.md>
- <https://docs.postiz.com/general/composer/media.md>
- <https://docs.postiz.com/general/introduction.md>
- <https://docs.postiz.com/general/platforms/overview.md>
- <https://docs.postiz.com/general/posts/actions-and-stats.md>
- <https://docs.postiz.com/general/settings/developers.md>
- <https://docs.postiz.com/general/troubleshooting/uploads.md>
- <https://docs.postiz.com/llms.txt>
- <https://docs.postiz.com/mcp/introduction.md>
- <https://docs.postiz.com/public-api>
- <https://docs.postiz.com/self-host/configuration/token-encryption.md>
- <https://github.com/gitroomhq/postiz-agent>
- <https://github.com/gitroomhq/postiz-app>
- <https://github.com/gitroomhq/postiz-app/blob/main/apps/orchestrator/src/workflows/post-workflows/post.workflow.v1.1.3.ts>
- <https://github.com/gitroomhq/postiz-app/tree/main/libraries/nestjs-libraries/src/chat/tools>
- <https://github.com/gitroomhq/postiz-app/tree/main/libraries/nestjs-libraries/src/integrations/social>
- <https://postiz.com/mcp>
- <https://postiz.com/pricing>
- <https://registry.npmjs.org/postiz/latest>

### Mixpost

- <https://docs.mixpost.app/>
- <https://docs.mixpost.app/api/>
- <https://docs.mixpost.app/api/errors>
- <https://docs.mixpost.app/cli/>
- <https://docs.mixpost.app/mcp/>
- <https://docs.mixpost.app/mcp/tools>
- <https://docs.mixpost.app/pro/>
- <https://docs.mixpost.app/server>
- <https://docs.mixpost.app/using/>
- <https://docs.mixpost.app/using/approvals>
- <https://docs.mixpost.app/webhooks/>
- <https://github.com/inovector>
- <https://github.com/inovector/mixpost>
- <https://github.com/inovector/mixpost-cli>
- <https://mixpost.app/pricing>
- <https://mixpost.app/self-hosted>

### Publer

- <https://publer.com/blog/publer-mcp/>
- <https://publer.com/docs/analytics/export.md>
- <https://publer.com/docs/getting-started/authentication.md>
- <https://publer.com/docs/getting-started/rate-limits>
- <https://publer.com/docs/getting-started/rate-limits.md>
- <https://publer.com/docs/llms.txt>
- <https://publer.com/docs/overview.md>
- <https://publer.com/docs/posting/create-posts.md>
- <https://publer.com/docs/posting/create-posts/media-handling.md>
- <https://publer.com/docs/posting/update-posts/unpublished-posts>
- <https://publer.com/help/en/article/how-to-get-notified-about-my-failed-posts-acjw20>
- <https://publer.com/help/en/article/how-to-set-up-and-use-publers-mcp-server-14orlq0/>
- <https://publer.com/help/en/article/professional-vs-business-vs-enterprise-plans-1sge3f7>
- <https://publer.com/help/en/article/what-are-publers-plans-and-pricing-15h4yqh/>
- <https://publer.com/plans>
- <https://publer.com/trust-center>

### Hootsuite

- <https://apidocs.hootsuite.com/docs/api/index.html>
- <https://apidocs.hootsuite.com/docs/api/swagger.yaml>
- <https://blog.hootsuite.com/social-media-mcp/>
- <https://developer.hootsuite.com/docs/the-hootsuite-platform> (returned empty content)
- <https://developer.hootsuite.com/docs/webhooks> (returned empty content)
- <https://help.hootsuite.com/hc/en-us/articles/115005151107-Scheduled-message-failure> (returned HTTP 401)
- <https://hootsuite.com/docs>
- <https://www.hootsuite.com/integrations/mcp>
- <https://www.hootsuite.com/plans>
- <https://www.hootsuite.com/trust-center/compliance>

### Postbase

- <https://docs.postbase.so/api/authentication.md>
- <https://docs.postbase.so/api/posts.md>
- <https://docs.postbase.so/general/introduction>
- <https://docs.postbase.so/mcp/overview.md>
- <https://docs.postbase.so/using/media.md>
- <https://github.com/harshalone/postbase> (unrelated project of the same name; cited only to disambiguate)
- <https://github.com/postbasehq/mcp>
- <https://github.com/postbasehq/postbase>
- <https://github.com/postbasehq/postbase/blob/main/.env.example>
- <https://github.com/postbasehq/postbase/blob/main/lib/crypto.ts>
- <https://github.com/postbasehq/postbase/blob/main/lib/publish/run.ts>
- <https://github.com/postbasehq/postbase/blob/main/lib/webhooks.ts>
- <https://github.com/postbasehq/skills>
- <https://www.postbase.so/pricing>

### OpusClip

- <https://api.opus.pro/api/mcp>
- <https://help.opus.pro/api-reference/agent-setup.md>
- <https://help.opus.pro/api-reference/claude-connector>
- <https://help.opus.pro/api-reference/endpoints/social-posting/overview.md>
- <https://help.opus.pro/api-reference/endpoints/social-posting/publish-post.md>
- <https://help.opus.pro/api-reference/endpoints/social-posting/schedule-post.md>
- <https://help.opus.pro/api-reference/overview.md>
- <https://help.opus.pro/api-reference/webhook.md>
- <https://help.opus.pro/docs/article/opusclip-data-security-standards.md>
- <https://help.opus.pro/docs/article/posting-rate-limits>
- <https://help.opus.pro/docs/article/scheduler-faq-troubleshoot.md>
- <https://help.opus.pro/llms.txt>
- <https://www.opus.pro/pricing>

### Other tools

- <https://github.com/ayrshare/ayrshare-social-media-api-claude-plugin>
- <https://github.com/n8n-io/n8n>
- <https://github.com/ndesv21/socialclaw>
- <https://github.com/tayler-id/social-media-mcp> (inactive since March 2025; example of a small MCP repo)
- <https://github.com/trypostit/trypost>
- <https://github.com/typefully/agent-skills>
- <https://support.typefully.com/en/articles/13128440-typefully-mcp-server>
- <https://typefully.com/ai-agents.md>
- <https://www.ayrshare.com/pricing/>
- <https://zernio.com/pricing>
