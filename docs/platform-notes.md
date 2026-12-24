# Platform notes

What is known about each platform's limits and quirks, with a source for every line. The planner's defaults come from here. When a platform changes, update this page and the matching default in `social_planner/model.py` in the same pull request.

Lines marked "field report" come from people running the skill, not from platform documentation. They say when and how often the behaviour was seen.

## Meta (Facebook Page and Instagram professional account)

| Topic | Note | Source |
|---|---|---|
| Error 1390008 | Seen in Meta Business Suite after about 20 Reel uploads in one day from one login, with "You're temporarily blocked from performing this action". It behaves like an account integrity restriction, not an API quota: switching tools does not lift it. | Field report, December 2026 |
| Error 368 | Graph API code for a temporary block for policy violations | [Meta error handling guide](https://developers.facebook.com/docs/graph-api/guides/error-handling) |
| Facebook Reels API cap | 30 Reels per Page per 24 h through the Reels Publishing API | [Meta Reels publishing guide](https://developers.facebook.com/docs/video-api/guides/reels-publishing/) |
| Instagram API cap | `content_publishing_limit` reports a quota of 50 API-published posts per account in a rolling 24 h. Read it live, because Meta's guides also mention 100 | [Meta content_publishing_limit](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit) |
| Link stickers on Stories | Cannot be added through the Instagram API. Linked Stories are posted by hand: see the next row for what Business Suite allows | [Meta IG media reference](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media) |
| Story links in Business Suite | With only the Facebook Page selected, "Add link" works on a scheduled video Story. With only the Instagram account selected, "Add link" is disabled for a video Story, so a linked one has to be posted from the Instagram app. Image Stories were not checked | Field report, 3 Facebook and 4 Instagram Stories, December 2026 |
| Reading back a scheduled Story | Scheduled Stories have their own list in Business Suite, under `/latest/posts/scheduled_stories`. A row shows the length, date and time, but no caption and no link. The account is in the `item.businessContentInfo.placements` React property (`FB_PAGE` or `IG_ACCOUNT`) and the post id in `item.id`. Check the link in the composer before scheduling: the button reads "Edit link" once it is set | Field report, December 2026 |
| One composer for both | Posting one Reel to Facebook and Instagram from one Business Suite composer dropped the caption on one side. The planner issues one platform at a time | Field report, December 2026 |
| Replaced Reels | Moving a scheduled Reel to Drafts leaves a "Failed to publish" row in the planner list and a draft that never publishes | Field report, December 2026 |
| Facebook link limit | Business Suite stopped one Page at 8 posts with a link in a calendar month: "You've used all 8 of your Facebook links this month. Your limit resets January 1." Schedule stays disabled while the caption holds a URL, and the same post goes through without it. Instagram captions with a URL were not affected. The Story composer still accepted a link on 3 Facebook Stories after the limit was reached; whether the link shows once they are live is not verified. The planner does not count links. The number may differ for other Pages | Field report, one Page, December 2026 |
| Post id in Business Suite | Long numbers in the HTML of a scheduled-list row belong to image file names, such as the thumbnail or the Page avatar, and can change between reads. The post id is the `item.id` React property on the row. Without it, leave out `--platform-id`: the audit then matches by time and caption | Field report, December 2026 |
| Invite people who reacted | Acting as the Page, Creator Dashboard, Engagement, Invite people (`/professional_dashboard/invite_people/`) lists posts with the number of people who reacted and do not follow, with "Select people to invite" and "Send invites". Business Suite showed no such option on the same Page. Not every Page may have it, and no limit is shown | Field report, one Page, December 2026 |
| Facebook Reels length | No length or format limit for Reels on Facebook since June 2025. The planner warns over 90 s, the commonly reported Reels API limit | [Meta newsroom](https://about.fb.com/news/2025/06/making-it-easier-create-videos-facebook/) |
| Instagram Reels length | The Reels camera records up to 20 minutes. The planner warns over 180 s, beyond which Reels are not recommended to new audiences | [PetaPixel](https://petapixel.com/2025/11/25/instagram-updates-camera-so-you-can-film-20-minute-reels), [Buffer](https://buffer.com/resources/instagram-reels-length) |
| Story clip length | Instagram 60 s per clip, Facebook 120 s | [Kapwing](https://www.kapwing.com/resources/how-to-post-60-second-instagram-story/), [Hootsuite](https://blog.hootsuite.com/how-long-should-a-social-media-video-be/) |

## YouTube

| Topic | Note | Source |
|---|---|---|
| Shorts length | Up to 3 minutes, square or vertical | [YouTube Help](https://support.google.com/youtube/answer/15424877) |
| End screens | On the last 5 to 20 seconds of a video that is at least 25 seconds long, with up to four elements in 16:9 | [YouTube Help](https://support.google.com/youtube/answer/6388789) |
| Related video on a Short | Added after the upload; it can point to a video, a Short or a live stream | [YouTube Help](https://support.google.com/youtube/answer/14075157) |

## X

| Topic | Note | Source |
|---|---|---|
| Video length | 140 s for accounts without Premium | [X Help](https://help.x.com/en/using-x/premium-longer-videos) |
| Automation | Scripting the X website can lead to permanent suspension. Bulk following is not allowed, and an AI reply bot needs written approval from X | [X automation rules](https://help.x.com/en/rules-and-policies/x-automation) |
| Links | X rewrites links to t.co, so the planner compares captions with every URL masked | [X Help](https://help.x.com/en/using-x/url-shortener) |
