# Two manifests on one login

`news/manifest.json` and `shorts/manifest.json` live in different folders but name the same Meta login, `meta-example`. They share one session, one reservation, one 24 h count and one restriction. An upload recorded through `news` counts against `shorts` too, so two folders never double the daily budget.

Try it with a throwaway planner home:

```bash
export SOCIAL_PLANNER_HOME="$(mktemp -d)"
```

```bash
python3 skills/social-planner/planner.py --manifest examples/shared-login/news/manifest.json --no-probe status
```

`status` names the login and its ledger under `$SOCIAL_PLANNER_HOME/ledgers/meta-example.jsonl`. Run it with `shorts/manifest.json` and it names the same ledger.
