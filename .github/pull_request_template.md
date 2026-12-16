## What & why

## How it was verified
- [ ] `make lint` and `make test` pass
- [ ] `make eval-smoke` passes (or the baseline change is explained below)
- [ ] Frontend: `npm run lint && npm run typecheck && npm run build`; `make e2e` for UI changes
- [ ] Ran it for real (request, screenshot or trace), not only tests

## Checklist
- [ ] No secrets, PDFs or `references/` content committed
- [ ] Prompts changed? Front-matter version bumped and FakeLLM handler updated
- [ ] Answer format changed? `PIPELINE_VERSION` bumped
- [ ] Design decision? ADR added in `docs/adr/`. Something broke? Entry in `docs/lessons.md`
