# Issue 797 — Dashboard card-grid evidence

Private browser run against the isolated PostgreSQL database `minime_issue797_test` on Ubuntu `192.168.0.194`; no public URL or production database was used.

Command:

```bash
./node_modules/.bin/playwright test e2e/dashboard-active-change.spec.ts --project=chromium
```

Result: 5 passed. The run covers 3+1 cards at wide desktop, 2+2 at intermediate width, one column on mobile, no-run/no-evidence, human attention versus technical capacity wait, and an online reconnection refresh that changes only Beta.

Screenshots:

- [Wide desktop](dashboard-desktop.png)
- [Intermediate](dashboard-tablet.png)
- [Mobile](dashboard-mobile.png)
