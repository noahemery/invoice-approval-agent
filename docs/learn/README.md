# Learn how this agent works

This is a walkthrough of the whole project for anyone who wants to understand it or build something like it. It follows one invoice from PDF to payment, then shows how the agent was tested and put online.

You should be able to read some Python. You don't need to know accounting or have built an AI agent before. No step here needs an API key or costs anything.

## A few words first

- **Vendor:** a company that sells something to yours and sends an invoice for it.
- **Purchase order:** what your company agreed to buy, and at what price.
- **Receipt:** the record of what actually arrived.
- **Escalate:** don't pay, and send the invoice to a person with the reasons.

A fair invoice bills for things that were ordered, at the agreed price, that arrived and haven't been paid for yet. The agent's job is to check that.

## Set up

You need git, Docker and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
git clone https://github.com/noahemery/invoice-approval-agent
cd invoice-approval-agent
cp .env.example .env
docker compose up -d --wait db
uv run --env-file .env invoice-agent setup-db
uv run --env-file .env pytest
```

If the tests pass, you're ready. To see what you're about to study, try the [live demo](https://ubyzut2sh2c3kslsv3ww6uzkx40pycol.lambda-url.us-east-2.on.aws).

## The walkthrough

### Part 1: follow one invoice

| Stop | The question it answers |
| --- | --- |
| [Foundation](1-foundation.md) | What does the system store, and what does the database itself refuse to do? |
| [Reader and matcher](4-reader-and-matcher.md) | How does a PDF turn into a suggested match? |
| [Page check](4b-page-check.md) | What if the invoice tricks the model that reads it? |
| [Payment rules](3-payment-gate.md) | Who decides whether money moves? |
| [MCP server](2-mcp-server.md) | How is each part kept to only what it's allowed to do? |

### Part 2: find out if it works

| Stop | The question it answers |
| --- | --- |
| [Test data](7-test-data.md) | Where do the invoices and the right answers come from? |
| [Evaluation](9-evaluation.md) | How often is it right, and how sure can you be? |
| [Attack invoices](10-attacks.md) | What happens when an invoice tries to fool the AI? |

### Part 3: go further

| Stop | The question it answers |
| --- | --- |
| [AWS](12-aws.md) | How do you put it online without strangers running up the bill? |
| [Fine-tuned model](13-fine-tuned-model.md) | Can a small model you train yourself do the reading? |

Short on time? Read the reader and matcher, the page check and the payment rules. They hold the main idea.

## How to use each page

1. **Read it with the code open.** "Follow one example" names the file and function to start in.
2. **Break it.** Make the small change the page suggests, and guess which test will fail before you run it.
3. **Put it back** with `git restore .`, which undoes every change you've made to the project's files.
4. **Check your understanding.** Answer the questions at the end out loud before you open the answers.

## What to take away

By the end, you should be able to explain:

- why a model never decides whether to pay
- what happens when a model is fooled, including the gap that is still open
- how anyone can know the rules are right
- why a good practice score isn't proof
