# Putting QuantX on a server

QuantX is not deployed. It is built for one person on their own computer, and that use needs none of this page.

## Settle these first

1. **Data rights.** Prices come from NSE, BSE, AMFI and Yahoo Finance. Showing them to other people may need a licence, even for free. Ask each source.
2. **Regulation.** Publishing verdicts on securities to the public in India may need SEBI registration. Ask a qualified adviser.
3. **Legal pages.** `web/privacy.html` and `web/terms.html` are drafts. A lawyer should check them, and the operator's name and contact details are missing.
4. **One user.** There is one password and one set of holdings and practice accounts. Everyone who signs in sees and changes the same ones, so QuantX is not ready to offer accounts to the public.

## What the code does with a public address

Setting `QUANTX_URL` changes these things:

- The homepage, privacy policy and terms are open. The dashboard and all of its data need the password.
- Nobody counts as the owner, including someone at the server, and phone settings cannot be changed.
- The sign-in cookie is sent only over HTTPS, and browsers are told to use only HTTPS.
- The three open pages get full addresses for search engines and link previews, with `robots.txt` and `sitemap.xml`. Everything else asks not to be indexed.

## Steps

1. Buy a domain and point it at the server.
2. Install QuantX as in the README, under a user account that is not an administrator.
3. Choose the password. It is typed in the terminal and only a salted hash is kept:

   ```
   python -m quantx password
   ```

4. Start QuantX with the address. It listens only on the server itself, on port 8000:

   ```
   QUANTX_URL=https://example.com python -m quantx serve
   ```

5. Install Caddy, put the domain in `deploy/Caddyfile`, and start it. Open only ports 80 and 443 in the firewall.
6. Check that `https://example.com/app.html` asks for the password, and that `http://` moves to `https://`.
7. Back up `data/` daily. It holds the practice accounts, the forecast record and the simulator's record, which cannot be downloaded again.

These steps have not been run on a real server. The sign-in rules, headers and search files are covered by tests; the certificate and the proxy are not.

## Limits to know about

- Sign-in allows five wrong passwords in five minutes, counted for everyone together. Someone could use this to keep you out for a while, but not to get in.
- There is no monitoring or automatic backup.
