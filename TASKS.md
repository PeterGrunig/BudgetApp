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
- [ ] Build budget dashboard views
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
