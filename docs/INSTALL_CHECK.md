# Installation and account verification

The test used a disposable Ghostfolio account on a real server. The holdings, fees and cash were invented. No personal portfolio, account token or model key was used for the integration check. The cloud evaluation used isolated fixtures in separate processes.

## Environment

- Windows host with Ubuntu 24.04 on WSL2. The Docker daemon used its own temporary storage, a private Unix socket and Docker Engine 29.1.3 with Compose 2.40.3.
- Ghostfolio 3.107.0 with PostgreSQL 15 and Redis 8. The tested Ghostfolio image digest was `sha256:fc0a45c54384b939a16eb570e18322e9266fdc398ec3e46d664ccdd6c0d0c54d`.
- Python 3.12.16 in the backend container. The frontend ran in Nginx. Desktop and mobile browser checks used Chrome at 1366 and 390 pixels.

## What the release check exercised

1. Verified the distribution checksum and unpacked a clean source ZIP. The extracted folder had neither a Git checkout nor a local credentials file. Both containers reached healthy status. In the first cold build, the interval from starting Compose to the first observed demo verdict was 64 seconds. Build time depends on hardware and download speed.
2. Repeated the demo after a restart. Occupied port 3000 using a separate container and confirmed that changing the frontend and backend ports to 3011 and 8011 recovered the installation.
3. Registered a temporary user through the Ghostfolio signup API. Confirmed the empty-account status. An invalid test token was rejected and the app owner remained signed in.
4. Used Ghostfolio’s own API to set an EUR base currency, add two accounts, record two purchases of the same manual instrument and supply a controlled price history. Compared the agent’s read-only integration with Ghostfolio over both the Docker host gateway and a shared network joining two Compose projects.
5. Verified owner sign-in, keyboard navigation, the connection result, sign-out and return to the guest demo. The browser received a status and next step. No holding values appeared on that page. Private portfolio, risk, sessions, chat and direct execution routes stayed inaccessible without a model key. Server-side checks inspected the synthetic adapter values directly.
6. Repeated the account test on a fresh internal Docker network with no host ports. The script removes this disposable stack and its volumes after the test.

## Expected and observed values

| Scope | Shares | Investments | Cash | Total | Net change | Fees |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Brokerage | 6 | €1,020 | €125 | €1,145 | −€92 | €2 |
| Retirement | 4 | €680 | €30 | €710 | −€1 | €1 |
| Both | 10 | €1,700 | €155 | €1,855 | −€93 | €3 |

The two purchase prices were €185 and €170. At a current price of €170, the six Brokerage shares were down €90 before fees. Total fees were €3. Ghostfolio reported a negative YTD return in all three scopes.

## Corrections made after the RC1 check

- Login and portfolio reads can both return 403. The app now distinguishes rejection at login from insufficient read permissions.
- The details request asks for market fields. On the pinned server, omitting them raised the incomplete-data flag even when the amounts were present. The app continues to reject responses that actually carry an error flag.
- Currency positions also appeared in the cash summary. The adapter counts cash once and checks the filtered balance for scoped requests. A global investment total can remain in a filtered response.
- Activity currency can be null when it matches the instrument’s currency. Transaction analysis now uses the nested profile and compares timestamps in UTC.
- ZIP permissions prevented Nginx from reading the app icon. Both the packager and frontend image now handle static file permissions, and the browser smoke test requires the logo to decode.

## Reproduce the isolated check

Run `python scripts/check_ghostfolio_install.py` from a trusted checkout with Docker, Compose and Python 3.11+ installed. The script builds the backend, starts a fresh Ghostfolio stack and tests an owner without a model key. The app’s separate interactive setup and network options are in the [README](../README.md#owner-setup).

The results apply to this server version and test data. They do not establish compatibility with hosted or restricted accounts, other server versions or arbitrary brokerage imports.
