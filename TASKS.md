# Personal Budget App — Task Board

**Target:** 2 weeks / approximately 19 hours

**Goal:** Record purchases from an iPhone through Telegram, categorize them with GPT, and track spending in a privately hosted dashboard on a Raspberry Pi 3.

## Day 1 — Project setup (2 hours)

- [x] Create a private GitHub repository
- [x] Set up a Python virtual environment
- [x] Create a Telegram bot using BotFather
- [x] Create an OpenAI API project and key
- [x] Configure environment variables and `.gitignore`

## Day 2 — Database (2 hours)

- [x] Create SQLite database
- [x] Define transaction and category tables
- [x] Implement adding, editing, and deleting expenses
- [x] Implement monthly spending queries
- [x] Test database operations

## Day 3 — Telegram bot (2 hours)

- [x] Receive and respond to commands
- [x] Restrict commands to configured Telegram user ID and private chats
- [x] Connect bot to database service layer
- [x] Implement expense confirmation after commit
- [x] List categories and recent transactions; delete by transaction ID
- [ ] Implement `/undo` command

## Day 4 — GPT integration (2 hours)

- [x] Connect to OpenAI Responses API with Structured Outputs
- [x] Define and validate structured transaction output
- [x] Pass database category IDs, names, and descriptions dynamically
- [x] Add persistent user-confirmed category preferences
- [x] Add a separate real-API categorization evaluation script
- [ ] Evaluate 20 purchase descriptions against the live API

**Milestone:** Send a purchase from an iPhone, categorize it with GPT, save it in SQLite, and receive a Telegram confirmation.

## Day 5 — Raspberry Pi deployment (1 hour)

- [ ] Install dependencies on Pi
- [ ] Clone GitHub repository
- [ ] Configure Tailscale
- [ ] Create systemd service
- [ ] Configure database backups
- [ ] Test purchases away from home

**Milestone:** Start using the bot for real purchases.

### Raspberry Pi deployment readiness

- [x] Move category details, colors, descriptions, archive/restore, and remembered preferences to a dedicated Categories page
- [x] Keep Settings focused on data management and system status
- [x] Add minimal web health and read-only database readiness endpoints
- [x] Add Telegram heartbeat freshness reporting without paid API health calls
- [x] Add a consistent SQLite backup command suitable for manual or systemd timer use
- [x] Bind dashboard deployment instructions to localhost and document private Tailscale Serve access
- [x] Preserve CSRF, origin checks, Telegram authorization, and destructive operation confirmations
- [x] Add categories, status, health, readiness, and heartbeat regression tests

### Pre-deployment reliability audit

- [x] Run the full suite before changes and preserve the existing 80 regression tests
- [x] Verify file-backed test database isolation, foreign keys, and SQLite busy timeout
- [x] Test concurrent pay-period initialization and one-time allocation snapshots
- [x] Test simultaneous dashboard-style and Telegram-style writes against the same SQLite file
- [x] Run a fixed-seed mixed-operation sequence against an independent balance ledger
- [x] Test Telegram multi-transaction save atomicity and duplicate protection
- [x] Restore a realistic SQLite backup into a separate database and verify financial state and SQLite integrity
- [x] Verify destructive operations stop when required backup creation fails
- [x] Require CSRF-protected POST for backup creation/download; no data-management operation uses GET
- [x] Document test commands and remaining reliability limitations
- [ ] Add browser automation with Playwright when a browser runtime is available
- [ ] Diagnose Telegram heartbeat reliability; Telegram messaging remains operational

### Database backup management and recovery

- [x] List private database backups with timestamp, size, and reason in Settings
- [x] Add CSRF-protected backup creation and safe per-backup downloads
- [x] Validate SQLite integrity, foreign keys, core schema, and current schema compatibility on a staged copy
- [x] Support existing safe migrations during backup validation without modifying the selected backup
- [x] Add offline restore preview and typed RESTORE confirmation
- [x] Create a pre-restore safety backup and recover it if replacement or verification fails
- [x] Restore through SQLite backup API with WAL checkpointing and connection-pool disposal
- [x] Verify transaction, category, preference, budget, allocation, rollover, funding, dedupe, and Undo state after restoration
- [x] Document stopped-service requirement and Raspberry Pi SD card recovery steps
- [ ] Add online upload/restoration only if cross-process maintenance locking is implemented

## Days 6–9 — Web dashboard (4 hours)

- [x] Set up FastAPI and Jinja2
- [x] Build transaction history page with filtering and CRUD
- [x] Add spending breakdown and daily spending charts
- [x] Add month selection and monthly income/expense summary
- [x] Implement transaction editing and optional category preference learning
- [x] Add category and remembered preference settings
- [x] Make dashboard mobile friendly
- [ ] Implement budgets and recurring transaction features

## Days 10–12 — Budgeting features (3 hours)

- [x] Add database and service layer for configurable 14-day category budgets with rollover
- [x] Snapshot per-period allocations and calculate positive or negative rollover from transactions
- [x] Document payday, tracking start, timezone configuration, and budget service interfaces
- [x] Add Telegram budget confirmations and `/budget` command with authorized Undo callbacks
- [x] Build budget setup, activation, schedule preview, and active envelope dashboard
- [x] Add historical period navigation, category and funding history, and read-only next-period preview
- [x] Add period allocation overrides and future default allocation editing
- [x] Add database export, budget reset, transaction clear, preference clear, and confirmed factory reset
- [x] Verify reset backups, CSRF, local administrative access, and failed-backup behavior
- [x] Fix expenses recorded before first envelope membership and activation-day income preview
- [x] Use multiprocessing spawn for the cross-process reset lock regression

## Phase 3B — Budget dashboard and data management

- [x] Implement setup workflow for expense categories, default allocations, opening funds, and first allocation preview
- [x] Add one Start Budgeting setup submission for immediate activation or future payday scheduling
- [x] Display current, historical, and read-only future pay periods using budget services
- [x] Show unallocated funding and category envelope reconciliation
- [x] Add period overrides, future default changes, category history, and funding history
- [x] Add safe Settings data export and destructive operations with confirmations and backups
- [x] Add dashboard integration tests for setup, activation, read-only previews, resets, CSRF, and backup failures
- [x] Simplify initial setup to one atomic start-or-schedule form with live allotment and funding preview
- [x] Make positive biweekly allotments active automatically and zero allotments preserve accumulated balances
- [x] Simplify active category budget cards and consolidate future allotment editing
- [x] Add direct setup activation, future scheduling, exact 14-day next payday, current-period adjustment, and reconciliation regressions
- [ ] Add recurring expenses
- [ ] Add recurring income
- [ ] Implement scheduled transaction generation
- [ ] Calculate remaining budgets and projected savings

## Days 13–14 — Refinement (3 hours)

- [ ] Review real transactions
- [ ] Improve categorization prompt
- [ ] Test service recovery after reboot
- [ ] Test duplicate prevention
- [ ] Test database backup and restore
- [ ] Improve dashboard appearance

## Phase 3A — Income funding and data management

- [x] Add a derived income-funded unallocated envelope with historical allocation-aware spending
- [x] Add opening funds, funding shortfalls, funding history, and financial reconciliation
- [x] Add consistent SQLite backups and transactional reset/clear service operations
- [x] Test three-period funding, historical corrections, missed periods, reset behavior, and fresh initialization
- [x] Document funding and data-management service interfaces

## Pre-dashboard correctness and activation

- [x] Add inactive, scheduled, and active budget lifecycle with atomic, idempotent activation
- [x] Preview opening funding and optional pre-activation transaction history before activation
- [x] Preserve disabled category envelopes and reconcile individual and aggregate balances
- [x] Remove implicit default allocation seeding from startup and normal reads
- [x] Archive categories that have financial history; protect Income and Uncategorized
- [x] Replace reusable integer-ID Undo callback data with persistent transaction tokens
- [x] Coordinate backup and destructive resets with SQLite cross-process write reservation
- [x] Add deterministic activation, rollover, migration, archival, and funding reconciliation regressions
- [x] Document budget service interfaces for dashboard work
- [ ] Build budget dashboard views

## Future backlog (not part of version 1)

- [ ] Add Apple Shortcuts for quick expense entry
- [ ] Collect original messages and corrected categories as training data
- [ ] Train a local Naive Bayes classifier
- [ ] Compare classifier accuracy, latency, and memory usage against GPT
- [ ] Deploy local classifier on the Pi
- [ ] Use GPT as a fallback for low-confidence predictions

## Implementation notes

- Store money as integer cents, not floating-point values.
- Keep API keys and the database out of Git.
- Keep the GPT model configurable through environment variables.
- Use Telegram long polling and private Tailscale access rather than public port forwarding.
- Keep expense entry under five seconds; use an uncategorized category when appropriate.
- Treat the schedule as an estimate, not a deadline.
