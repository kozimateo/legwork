<h1 align="center">legwork</h1>
<p align="center"><b>Quotes without the phone calls.</b><br>Describe a job once. Legwork finds local pros on OpenStreetMap, drafts an email, a text and a call script for each, sends only what you approve, reads the replies and ranks the quotes. Then it drafts the booking.</p>

![Legwork: job brief, outreach drafts and ranked quotes](docs/hero.webp)

## Flow

1. **Brief.** One sentence of what you need, where and when. Legwork picks the trade (plumber, electrician, locksmith, movers, mechanic…).
2. **Find.** It searches OpenStreetMap around your area for businesses that publish a phone or email. You can also paste your own list, or try the demo businesses.
3. **Draft.** Each business gets a quote request by email (or SMS if there's no email) plus a call script, written to get comparable answers: price, what's included, and the earliest slot.
4. **Approve.** Nothing leaves without a click on that exact message. With your SMTP or Twilio credentials set, Approve sends it; without them, Approve marks it ready and you copy it out.
5. **Compare.** Paste replies in, or log what was said on a call. Legwork pulls out prices (including ranges like 120–150 EUR), dates and times, what's included (parts, call-out, VAT), and declines. It ranks the answers by price and availability.
6. **Book.** One click drafts the booking message to the chosen pro, again waiting for your approval.

![Ranked quotes with the best answer highlighted](docs/quotes.webp)

## Run

```sh
pip install -r requirements.txt
python run.py            # http://127.0.0.1:8115, pick "Demo businesses" and "Simulate replies" to try it
python -m pytest -q
```

Optional sending (your own accounts, read from the environment):

```sh
export LEGWORK_SMTP_HOST=smtp.example.com LEGWORK_SMTP_PORT=587 LEGWORK_SMTP_USER=you@example.com LEGWORK_SMTP_PASSWORD=app-password LEGWORK_SMTP_FROM=you@example.com
export LEGWORK_TWILIO_SID=AC… LEGWORK_TWILIO_TOKEN=… LEGWORK_TWILIO_FROM=+30…
```

## Good manners built in

- One request per business per job, sent only with your approval. No bulk messaging and no follow-up spam.
- Business data comes from OpenStreetMap contributors (ODbL); only businesses that publish a phone or email are contacted.
- The demo businesses use fictional names and `.example` addresses.

## Limits

Reply parsing is rule-based; unusual phrasing may need a glance. Automated voice calling is not included: the call script is for you, or plug in a voice agent of your choice.

[AGPL-3.0](LICENSE)
