# Contributing to FamilyLifeOS

Thank you for looking. This guide is all you need. [AGENTS.md](AGENTS.md) and [coordination/README.md](coordination/README.md) are for work on the core, and you can skip both.

## What helps today

The design is written and the code has only just begun, so the useful jobs are small and mostly need no knowledge of the whole system. Open issues labelled [`good first issue`](https://github.com/shantanu2209/FamilyLifeOS/labels/good%20first%20issue) are ready to pick up. Each says what to do and how to check it. If that list is empty, run the [demo](README.md#run-it) on your computer and tell us in an issue what didn't work, or what wasn't clear.

You don't have to write code. If you know how Account Aggregator, BBPS, ABDM, DigiLocker, ONDC or Bhashini works in practice, telling us where a document is wrong is worth as much as a patch. So is a clear Hindi, Kannada or Tamil sentence.

## Only made-up data

This project is about families, money and health, and everything here stays public, old commits and closed issues included. So:

- **Use the Sharma family** from the [Data Model](docs/specs/Data_Model_Schema.md), or invent someone.
- **Never post anything real**, about yourself or anyone else: names, phone numbers, addresses, account or card numbers, UPI IDs, Aadhaar, PAN or ABHA numbers, bills, prescriptions, reports, or screenshots of your own apps.
- **Never post a key, token, password or consent handle**, not even from a sandbox or an expired one.
- **Don't "anonymise" a real record.** Write a new one by hand.
- **Never connect to a real bank, biller or health provider.** Everything runs against simulators.

If something real slips in, don't delete it quietly. [Report it privately](SECURITY.md), so that it can be removed from the history too.

## Making a change

1. **Pick an issue** and comment that you're taking it. For anything without an issue, open one first, so that you don't build something we can't merge.
2. **Fork the repository** and make a branch.
3. **Set up.** You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and, for the integration tests and the demo, a running Docker.

   ```sh
   uv sync
   uv run pre-commit install
   ```

4. **Make the change**, with a test if it changes what the code does.
5. **Check it.**

   ```sh
   uv run pytest
   uv run pre-commit run --all-files
   ```

   Without Docker, run `uv run pytest tests/unit` and leave the rest to the checks on your pull request.

6. **Open a pull request.** Say what changed, why, and how you tested it. One issue per pull request, please.

An automated review usually comes first. The founder then decides and merges every change personally, so a reply can take a while. If you've heard nothing and want to know why, ask on the pull request.

## Using AI tools

You may. You answer for every line you submit, so read it and run it first. We close pull requests that their author can't explain.

## What we can't take from outside

- **Changes to frozen specs.** Documents under `docs/specs/` and `docs/runbooks/` are contracts that other work depends on. If one is wrong, open an issue that quotes the sentence and says why.
- **Payment, consent and audit code**, until the parts it rests on exist. These are built in a fixed order, listed in the [Execution Plan](docs/Execution_Plan.md).
- **Settled decisions.** The [project tracker](docs/PROJECT_TRACKER.md) logs them with reasons. New information is welcome. Reopening one on taste isn't.
- **Changes made only to raise a contribution count**, such as rewording a sentence that was already clear.

## Licence

Your contribution comes under the [Apache License 2.0](LICENSE), like the rest of the repository, and you confirm that you have the right to give it. There is nothing to sign.

Every module stays free, and so do payment approval, consent, the audit log and safety alerts: they will never be premium. The founder may later sell premium features built separately on top of this code, which the licence lets anyone do. What you contribute stays public.

## Being decent

The [code of conduct](CODE_OF_CONDUCT.md) is short and applies everywhere the project does.
