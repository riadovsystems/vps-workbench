# Search Console, GA4 and page speed

English | [Українська](seo.uk.md)

`dev/tools/seo/seo.py` collects, for your sites:

- from **Search Console**: the queries and pages people found you with, whether a page is indexed, your sitemaps;
- from **Google Analytics 4**: visits, channels, landing pages, key events, countries;
- **page speed**: from PageSpeed Insights, or measured in a local browser.

The access to Google is **read only**: the tool asks for `webmasters.readonly` and `analytics.readonly` and cannot change
anything in your accounts. Its messages are in Ukrainian.

You need a Google account that has your site in Search Console, and Python 3.12 or newer. The setup takes one visit to
Google Cloud. Menu and button names below are from Google's documentation as of December 2026.

## 1. Install

From the root of the repository, in an environment of its own:

```bash
python -m venv dev/tools/seo/.venv
source dev/tools/seo/.venv/bin/activate          # Windows PowerShell: dev\tools\seo\.venv\Scripts\Activate.ps1
python -m pip install -r dev/tools/seo/requirements.txt
```

## 2. A Google Cloud project and a sign-in client

The client is how Google knows which program asks for your data. Choose one of two ways.

**Only you, with one Google account (shortest).** Open the
[Personal mode onboarding page](https://console.cloud.google.com/auth/overview/personal). Create a new project (or choose
an existing Personal mode one), choose the application type **Desktop app**, accept the terms, click **Continue**, then
**Download JSON**. The account that creates the project must be the one you sign in with in step 5.

**Another case** (a company account, or several accounts):

1. In the [Google Cloud console](https://console.cloud.google.com/), Menu > **IAM & Admin** > **Create a Project**, then
   **Create**.
2. Menu > **Google Auth platform** > **Branding** > **Get Started**. Enter an app name and a support email, choose the
   audience, enter a contact email, agree to the user data policy, click **Create**.
3. Audience **Internal** is available to Google Workspace organisations and lets only their members in. With
   **External**, open **Audience** and either add yourself under **Test users**, or click **Publish app**. While the app is
   in the **Testing** status, the sign-in stops working **after 7 days**. A published app that Google has not verified shows
   an "unverified app" warning at sign-in.
4. Menu > **Google Auth platform** > **Clients** > **Create Client**. Application type **Desktop app**, a name,
   **Create**. Download the JSON at once: the secret is shown only when the client is created.

## 3. Turn on the APIs

In the same project: Menu > **APIs & Services** > **Library**. Find each API, open it and click **Enable**:

| API | Needed for |
|-----|------------|
| Google Search Console API | `sites`, `export`, `inspect`, `sitemaps` |
| Google Analytics Data API | `ga4 report` |
| Google Analytics Admin API | `ga4 properties`, `ga4 key-events list`, finding the property of a site |
| PageSpeed Insights API | only if you want a key for `pagespeed`, step 8 |

Without GA4 you can skip the two Analytics APIs.

## 4. Put the client file in place

Save the downloaded JSON as `client.json` here, outside the repository:

| System | Path |
|--------|------|
| Linux, macOS | `~/.config/vps-workbench/seo/client.json` |
| Windows | `%USERPROFILE%\.config\vps-workbench\seo\client.json` |

Another place: set the variable `SEO_CLIENT`.

The account you sign in with must be able to see the data:

- **Search Console:** the site is added as a property (a Domain property is verified with a DNS record). For someone else's
  property the owner adds you under **Settings** > **Users and permissions** > **Add user**.
- **GA4:** in **Admin**, under **Property**, **Property access management**; the role **Viewer** is enough.

## 5. Sign in

```bash
python dev/tools/seo/seo.py auth
```

A browser opens. Choose the account and allow **both** accesses. The token is saved as `token.json` next to the client
(another place: `SEO_TOKEN`), and the command lists the properties it sees. The token is a password to your statistics:
do not send it anywhere and do not copy it into the repository.

On a server without a browser, run `auth` on your own computer and copy `token.json` to the same path on the server, with
permissions `600`.

## 6. List your sites

```bash
cp dev/tools/seo/sites.example.txt dev/tools/seo/sites.txt
```

Write your domains into `sites.txt`, one per line. Git ignores this file. Commands take the sites from it when you name
none.

## 7. The first report

```bash
python dev/tools/seo/seo.py export --days 28
python dev/tools/seo/seo.py ga4 report
```

`export` writes `data/seo/<site>/<date>/`: `query.csv`, `page.csv`, `country.csv`, `device.csv`, `query+page.csv`,
`query+country.csv`. Start with `query+page.csv`: which searches show which page, with clicks, impressions and the average
position. The data is about three days behind, and a new property has nothing for the first days.

`ga4 report` prints the tables and saves them as `ga4.json`. The property is found by the address of its web stream; if
that fails, take the number from `ga4 properties` and pass `--host example.com --property 123456789`.

`data/` is not in git. Another place: `SEO_DATA`.

## 8. Page speed

```bash
python dev/tools/seo/seo.py pagespeed                                     # home pages of the sites in the list
python dev/tools/seo/seo.py pagespeed --sitemap https://example.com/sitemap.xml
python -m playwright install chromium                                     # once, for `lab`
python dev/tools/seo/seo.py lab https://example.com/                      # without Google, in a local browser
```

`pagespeed` needs no sign-in. A key is **optional**: without it the quota is shared by everyone and often exhausted (error
429). To get one: Menu > **APIs & Services** > **Credentials** > **Create credentials** > **API key**, restrict it to
**PageSpeed Insights API**, **Create**. Then copy `dev/tools/seo/.env.example` to `dev/tools/seo/.env` and put the key after
`PSI_KEY=`, or set the variable `PSI_KEY`.

## Other commands

```bash
python dev/tools/seo/seo.py sites
python dev/tools/seo/seo.py inspect https://example.com/some-page
python dev/tools/seo/seo.py sitemaps
python dev/tools/seo/seo.py ga4 properties
python dev/tools/seo/seo.py ga4 key-events list --host example.com
python dev/tools/seo/seo.py export --site example.com --days 90
```

## When something does not work

| You see | What to do |
|---------|------------|
| «Немає токена», «Немає OAuth-клієнта» | steps 2, 4 and 5 |
| «API не ввімкнено» (403) | step 3, then wait a few minutes |
| «не має доступу» (403), «Немає ресурсу» | give the account access, step 4; `sites` shows what it sees |
| «Google не прийняв токен» every week | the app is in the Testing status, step 2 |
| the sign-in client has disappeared | Google deletes clients unused for six months (it writes to you 30 days before); create a new one |

## What has been checked

The commands without a client, a token or a list of sites, and the tests on made-up answers
(`python tests/check_seo.py`). **Not checked:** a real sign-in and real requests to Google from this repository, the
console pages themselves (only their documentation), Linux and macOS.
