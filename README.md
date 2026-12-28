# Instagram Manager

A local app that helps you run an Instagram page. It runs on your Mac and opens in your browser, where it calls itself Reel Engine.

- **Ideas:** scans news, trends and competitors, and suggests reels that fit your page
- **Scripts:** writes in your words, then checks the facts
- **Giveaways:** someone comments a keyword, gets a DM, taps a button and gets your link
- **Your page:** views, followers and how each reel did

Nothing goes out until you approve the exact words with your own passphrase.

It comes set up for Indian startup content, with an invented sample founder. You replace those with your own details.

## What you need

- A Mac. Windows and Linux are not supported yet
- [Claude Code](https://claude.com/claude-code), installed and logged in
- Python 3.15, and Node 22 for Cloudflare: `brew install python@3.15 node@22`
- An Instagram professional account linked to a Facebook Page
- Optional: a free Cloudflare account, so giveaways keep working while your Mac is off

## Set it up with Claude Code

Open Claude Code in an empty folder and paste this:

```text
Set up Instagram Manager on this Mac for me: https://github.com/rajatpaymint/instagramManager

I may not be technical. Go one step at a time, explain each step in plain words, and wait for me when I need to do something.

1. Check that this is a Mac, and check for Git, Homebrew, Python 3.15, Node 22 and Claude Code. List anything missing and ask before you install it.
2. Clone the repo. It makes its own folder inside this one, so work in there from now on. Read README.md and CLAUDE.md before you run anything.
3. Run the tests: python3.15 -m unittest. If any fail, show me the failure and stop.
4. Ask me, one question at a time, for my Instagram handle, who my audience is, my topics (with one line about each) and formats, my language, my usual posting times, anything I cannot film, and a few true facts about me, with any limits on using them. Save my answers in the my/ folder. For each file, copy the whole sample, change the values and keep every setting. Leave out the sample facts and the sample plan. Tell me about any sample value you keep. Never edit the sample files. Leave instagram_user_id empty, because the app fills it in. Mark a fact as confirmed only after I say it is correct.
5. Ask whether the example news sources, search words, competitors, scoring and script rules suit me. If not, help me choose my own and save them in my/. Test each news feed: it must be RSS with posts from the last 7 days. A Google News search feed is a good backup. Check that each competitor account exists.
6. Open start.command. The app calls itself Reel Engine. Tell me how to get my Instagram key and where to paste it in the app, under Sources. I will also choose an approval passphrase in the app.
7. Ask whether I want giveaways to keep running when my Mac is off. If I do, explain the Cloudflare setup, run npm ci in the cloud folder, and let me run cloud-setup.command myself.
8. Finish with a short list of what works, what is not set up yet, and what to try first.

Rules:
- Never ask me to paste a key, password or passphrase into this chat, and never print one or open .env. Keys go into the app only.
- Never invent anything about me. If you do not know, ask.
- Do not post, message, comment or take a giveaway live. I do that myself in the app.
- Do not upload my details anywhere or push to GitHub.
```

## Set it up by hand

1. `git clone https://github.com/rajatpaymint/instagramManager.git`, then open the folder.
2. Copy `config/page.json` to `my/config/page.json`, and put in your handle, audience and content. Leave `instagram_user_id` empty. The app fills it in.
3. Do the same for any other file you want to change. See "Make it yours".
4. Double-click `start.command` in Finder and choose a passphrase.
5. Add your Instagram key under Sources.

## Get your Instagram key

1. Make your Instagram account a professional one, and link it to a Facebook Page you manage.
2. Create an app at [developers.facebook.com](https://developers.facebook.com/apps).
3. Open the [Graph API Explorer](https://developers.facebook.com/tools/explorer/), choose your app, and make a user token with these permissions: `instagram_basic`, `instagram_manage_comments`, `instagram_manage_insights`, `instagram_manage_messages`, `pages_manage_metadata`, `pages_messaging`, `pages_read_engagement`, `pages_show_list`.
4. That token lasts only a short time. Exchange it for a long-lived one, which lasts about 60 days, with [Meta's guide](https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived).
5. Paste it into the app under Sources, and nowhere else. The app finds your account ID from it.

Meta's [overview](https://developers.facebook.com/docs/instagram-platform/overview) says Standard Access is enough for an account you own. Its page on [private replies](https://developers.facebook.com/docs/messenger-platform/instagram/features/private-replies/) also mentions Advanced Access, which needs app review. So before you promise anyone a giveaway, try it with a friend's account that has no role on your app.

## Make it yours

Your files go in `my/`, using the same names. Git ignores that folder, so updates never overwrite it and it is never uploaded.

| Copy this | To change |
|---|---|
| `config/page.json` | Handle, audience and posting times |
| `config/my_reels.json` | The formats and topics you make |
| `config/sources.json` | News feeds and search words |
| `config/competitors.json` | Accounts to learn from |
| `config/scoring.json` | How topics are scored |
| `config/budget.json` | The monthly spending cap |
| `knowledge/plan30.json` | Your own backup ideas |
| `knowledge/facts.json` | True facts about you. Agents use only the ones you confirm |
| `knowledge/compliance.md` | Rules every script must follow |
| `knowledge/hooks.md`, `knowledge/playbook.md` | Hook patterns and editing style |

The agents write for the audience, language and topics you put in these files, so you should not need to edit `prompts/`.

## Giveaways while your Mac is off

In Terminal, run `cd cloud && npm ci` once. Then double-click `cloud-setup.command`. It puts a small sender on your own Cloudflare account and stores your Instagram key there as an encrypted secret. Run it again after changing the key.

- Each person is messaged once for each giveaway.
- Meta allows one DM for each comment, within 7 days. More messages are allowed only within 24 hours of a reply.
- The option to skip the follow message works only for people who have messaged you before. Meta does not say whether anyone else follows you.

## Costs

- The agents use your Claude account. The app stops at the monthly cap in `config/budget.json`.
- Once your own page is set up, it scans competitors once a day while the app is open. That uses your Claude account too.
- Reading posts from X is optional and paid. It has its own cap in `config/sources.json`.
- Instagram's API is free. Cloudflare's free plan is enough for the giveaway sender.

## Privacy

Your keys stay in `.env` on your Mac, and on your own Cloudflare account if you set that up. Agents never see them. Your details, scripts and commenters' names stay in `my/`, `reels/` and `logs/`. The text agents work on is sent to Claude.

If you publish your own copy, list your private words in `my/private_terms.txt` and run `git config core.hooksPath tools/hooks`. Every push is then checked for private details.

## Update

`git pull`, then open the app again. If `cloud/worker.js` changed, run `cloud-setup.command` too.

## Tests

`python3.15 -m unittest`. For the Cloudflare sender: `cd cloud && npm ci && node test.mjs`.

## Licence

MIT. The fonts in `web/fonts` have their own OFL licences. This project is not made or endorsed by Meta or Instagram. Following Instagram's rules is up to you.
