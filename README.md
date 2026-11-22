# predoc-watch

Emails you when a new posting appears on https://www.predoc.org/opportunities,
tagging macro, finance, household finance, monetary, public finance / fiscal,
international trade and international finance ones as IMPORTANT.

## Setup (about 10 minutes)

1. **Gmail App Password.** Turn on 2-Step Verification for your Google account, then
   create an App Password (Google Account → Security → App passwords). Copy the 16 characters.
2. **Repo.** Create a new *private* GitHub repo and upload these files, keeping the
   `.github/workflows/predoc.yml` path.
3. **Secrets.** Repo → Settings → Secrets and variables → Actions → New repository secret:
   - `SMTP_USER` — your Gmail address
   - `SMTP_PASSWORD` — the App Password
   - `EMAIL_TO` — where to send alerts (can be the same address; comma-separate several)
4. **Test.** Actions tab → predoc-watch → Run workflow. The first run emails you the
   currently open postings that match your fields; after that you only get new ones.

## Tuning

Edit the `IMPORTANT` dictionary in `predoc_bot.py` to change which keywords trigger the tag,
and `EXCLUDE` for phrases a category should ignore (for example, "public finance"
doesn't count toward the Finance tag because it has its own).
Change the `cron` line in the workflow to check more or less often.

## Local testing

    pip install -r requirements.txt
    DRY_RUN=1 python predoc_bot.py
