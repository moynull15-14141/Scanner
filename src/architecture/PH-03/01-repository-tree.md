# SCANER Proposed Production Monorepo Tree (PH-03, not initialized)

```text
scaner/
├── apps/
│   ├── web/                      # React + TypeScript + Vite SPA/PWA
│   │   ├── src/
│   │   │   ├── app/              # shell, routing, navigation
│   │   │   ├── features/         # cases, profiles, documents, capture,
│   │   │   │                     # pdf-tools, templates, jobs, audit, settings
│   │   │   ├── components/       # shared UI (or packages/ui)
│   │   │   ├── i18n/             # bn + en catalogues (complete, no mixing)
│   │   │   └── api/              # generated client usage, SSE hooks
│   │   └── tests/
│   └── extension/                # TypeScript Manifest V3
│       ├── src/                  # background, content, popup, mapping
│       ├── public/manifest.json
│       └── tests/                # synthetic sites + browser tests
├── services/
│   ├── api/                      # FastAPI modular monolith
│   │   ├── src/scaner/
│   │   │   ├── core/             # config, errors, crypto ports, logging
│   │   │   ├── modules/
│   │   │   │   ├── identity_access/
│   │   │   │   ├── profiles/
│   │   │   │   ├── documents/
│   │   │   │   ├── capture/
│   │   │   │   ├── image_processing/
│   │   │   │   ├── ocr/
│   │   │   │   ├── extraction/
│   │   │   │   ├── pdf_tools/
│   │   │   │   ├── cases/
│   │   │   │   ├── templates/
│   │   │   │   ├── autofill/
│   │   │   │   ├── jobs/
│   │   │   │   ├── audit/
│   │   │   │   ├── backup/
│   │   │   │   └── settings/
│   │   │   │       # each: domain/ application/ infrastructure/ api/
│   │   │   ├── db/               # SQLAlchemy base, session, Alembic env
│   │   │   └── main.py
│   │   ├── migrations/           # Alembic versions
│   │   └── tests/                # unit, integration, contract, fixtures
│   └── native-host/              # extension native-messaging host (small)
├── packages/
│   ├── contracts/                # generated TS types from OpenAPI + enums
│   └── ui/                       # shared web components (if needed)
├── vendor/
│   └── native/                   # packaging-time: tesseract, tessdata, libs
│       └── manifest.json         # pinned versions + checksums + licences
├── packaging/
│   ├── windows/                  # installer, signing, smoke tests
│   └── linux/                    # optional tarball/AppImage later
├── docs/
│   ├── architecture/             # ADRs, this blueprint, PRD traceability
│   ├── security/                 # threat model, checklists
│   └── runbooks/                 # backup/restore, recovery, support
├── tools/                        # codegen, licence scan, fixture builders
├── .github/workflows/            # CI: lint, typecheck, tests, licence scan
├── pyproject.toml                # Python workspace + pinned deps
├── package.json                  # JS workspace
└── README.md
```

Dependency rules (CI-enforced): apps → packages/contracts (+ ui for web);
api modules → core and other modules' application interfaces only; no
module imports another module's infrastructure/ORM; contracts are generated,
never hand-edited; vendor/native is packaging input, never a runtime
system dependency. Feasibility code under `~/workspace/projects/scaner/
feasibility/` stays outside the production repo as reference; seed logic
(MRZ parser, resolution rules, mapping) is ported with tests, not copied
wholesale.
