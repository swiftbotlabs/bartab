# Bar Tab owner app

A static page (no build step, no dependencies) for the owner of a tab: it reads the tab with the realm's `TabInfo` over the
public RPC and shows the balance, the spend bar, the holds waiting for you, payees, the swap list and the ledger, in human
units. Approve, Reject, Freeze, caps, payees and the payee hold are signed in the Adena wallet; every action also gives the
exact `gnokey` command, so the page works without a wallet. It never sees a key.

    ?pkg=gno.land/r/<ns>/bartabv5&tab=<id>      # defaults: the live v5 realm on onyx-1, tab 1

Tests (a stubbed RPC and a recording stub of the wallet; one real read-only query in `live.mjs`):

    node app/test/run.mjs      # needs the playwright package; 18 checks
    node app/test/live.mjs

Chain data is only ever inserted as text; a Content-Security-Policy allows network access to the onyx RPC only.
