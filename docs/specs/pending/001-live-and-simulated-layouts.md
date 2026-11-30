# Spec 001 — Live and simulated layouts

> **Status:** PENDING — phases 1 (migrations), 2 (container persistence, atomic transfers), 3 (per-layout events) and 4 (layout-scoped routes) done
> **Criticality:** P1 for the hosted service. Today a redeploy wipes every container, and the simulator writes into the same storage that real callers would use.
> **Effort:** L (phases 1–6, each its own PR)
> **Prerequisites:** none. Rollout Phase 4 (tenant scoping) builds on this spec's layout-scoped routes and migration tooling.

**Goal:** Every layout runs **live** or as a **simulation**, never both. Live layouts keep their containers in Postgres across restarts. A simulation is an in-memory copy of a live layout, so generating containers and running the simulator can never change real data.

---

## Current state

| Concern | Today |
| --- | --- |
| Layouts and locations | Saved in Postgres through `LayoutManager` (`coopstorage/storage/layout_manager.py`) and `/v2/layouts/*` |
| Containers and transfer requests | Always in memory. `LayoutManager._create_storage` passes only a location store to `StorageDataStore`, so containers and transfer requests fall back to `InMemoryDataStore` |
| Visualizer, simulator, generator | Every v1 router (`routers/v1/`) is bound to one global `Storage` that belongs to no layout |
| Events | `Storage` publishes to global PyPubSub topics with no layout ID in the payload. `StorageEventBus` and `HeatmapTracker` subscribe to all of them, so once there is one `Storage` per layout, events from different layouts arrive mixed together |
| Schema | `containers` has a primary key of `id` alone, so two layouts can't reuse a container ID, and `transfers.container_id` has a foreign key to that single-column key. There is no migration tool: `init_db()` runs `metadata.create_all`, which never alters existing tables |
| Transfer requests | Never pending between calls. `Storage.handle_transfer_requests` resolves, reserves, moves and removes each request inside one locked call, and a request that isn't ready raises `NotImplementedError`. The store only holds a request while it is being processed, so no request or reservation outlives a restart |
| Transfer atomicity | One transfer writes the source location, the destination location and the container as separate commits. A crash partway through can take a container out of its source without placing it in the destination. Harmless in memory, but data loss on a live layout |

## Design

### Two modes

- **Live** is the layout saved in Postgres. Containers are saved too. Real callers (and later, API-key clients from rollout Phase 3) write here. Simulation endpoints return `409 {"code": "layout_is_live"}` for a live layout.
- **Simulation** is created from a live layout with `POST /v2/layouts/{id}/simulations`. It copies the source layout's locations, and by default its current containers, into a `Storage` that lives only in memory, registered under a new ID. It's never written to Postgres, which:
  - **guarantees isolation:** no code path from a simulation reaches the live tables;
  - **keeps the simulator fast:** the simulator writes on every move, and none of those writes go to the database;
  - **costs persistence:** a simulation is lost on restart. That's acceptable, since anyone can create another one from the live layout.

  Request body: `{"include_containers": true}` (the default). Pass `false` to start from empty locations.

### Identity and events

- `Storage` gains a `layout_id`, and every event payload carries it.
- **`EventSink` interface:** `Storage` publishes through an injected `EventSink` instead of calling PyPubSub directly. Inside a transaction the sink buffers events and publishes them when the transaction commits; on rollback it drops them, so subscribers never see a move that didn't happen. Outside a transaction (in-memory stores) it publishes straight away, as today.
- **`InProcessEventSink`** (the default) publishes to PyPubSub as now. `StorageEventBus` subscriptions and `HeatmapTracker` filter by `layout_id`; one process-wide bus stays, and a subscriber picks a layout when it subscribes. This keeps coopstorage self-contained as a library, locally and in tests.
- **`CoopPlatformEventSink`** (later, not in this spec's phases) publishes the same events to CoopPlatform's Events module ([CoopPlatform Spec 33, Amendment A](https://github.com/tylertjburns/CoopPlatform/blob/master/docs/specs/pending/33-events-service.md)) as app `coopstorage` with channel `layout:{id}`. Simulation events are sent with `persist: false`. The browser then streams from CoopPlatform using a stream token minted by coopstorage's backend. It's selected by configuration, and the in-process sink stays the default. It waits on Spec 33 with Amendment A being built, plus the shared Python publisher client (A5).

### Routes

The v1 routers become layout-scoped under `/v2/layouts/{layout_id}/…`, and each one resolves its `Storage` through `LayoutManager`:

| Area | Live | Simulation |
| --- | --- | --- |
| containers, transfer-requests, snapshot, events, heatmap, tree | yes | yes |
| locations (already in v2) | yes | read-only (a copy's structure is fixed) |
| generate, simulate start/stop/status | `409 layout_is_live` | yes |
| `DELETE` | deletes the layout and everything in it | discards the simulation |

`GET /v2/layouts` keeps listing live layouts only. `GET /v2/layouts/{id}/simulations` lists the active copies of one layout. The v1 global-storage routes stay unchanged until the UI no longer uses them, and are then removed in their own PR.

### Persistence (live only)

- **`SqlContainerDataStore`** follows `SqlLocationDataStore`'s design: scoped to one layout, with an in-process cache that loads lazily. A `Container` is stored as JSON (`uom`, `contents`, `uom_capacities`, `resource_qualifier`, `uom_qualifier`, `details`) through explicit encode and decode functions (`sql/container_codec.py`), not pickle, so a renamed class can't make saved rows unreadable. Nested ids keep their type, because `Resource`/`UnitOfMeasure` compare by id and qualifier lists rely on that. Lookups by ID normalize to `str`, because location slots store container IDs as strings once saved. Migration 0003 replaces `uom_name` with a full `uom` column, adds the qualifier and `details` columns, and drops `location_id`, since placement lives in the location's slots.
- **Transfer requests stay in memory.** They never outlive the call that creates them (see Current state), so there's nothing pending to save or to re-reserve on startup. Revisit this if requests are ever queued for later processing, which is one of the options in the TODO at `storage.py:468`.
- **Each transfer is one transaction** (phase 2b). The location and container stores share one session for the length of a transfer, so a crash leaves either the whole move applied or none of it.
  - **How:** `sql/session_scope.py` makes `get_session()` join an open `transaction()`. `StorageDataStore.transaction()` opens one per transfer criteria, and recursive unblocking moves join it. On rollback the stores' caches are dropped, so the next read reloads from the database.
  - **Limitation:** events still publish as each write happens, so a rolled-back transfer's `CONTAINER_MOVED` has already gone out to SSE subscribers. Phase 3's `EventSink` holds events until the transaction commits.

### Schema and migrations

- Add **Alembic**. The first migration records the schema as it is today, and the second:
  - makes `containers`'s primary key `(id, layout_id)`, with `ON DELETE CASCADE` from `layouts`;
  - drops `transfers.container_id`'s foreign key: a container that moves between layouts changes its key, so a transfer can't keep a reference to it. Both `transfers` layout foreign keys cascade on delete;
  - leaves `layouts` unchanged. The live/simulation mode needs no column, because simulations are never saved.
- Postgres `init_db()` runs the migrations instead of `create_all`. SQLite and the tests keep `create_all`, the same split as locker's `MigrateAsync`/`EnsureCreated`. One test upgrades an empty SQLite database and checks it matches `tables.py`. The migrations live inside the package (`coopstorage/storage/loc_load/data/migrations/`) so the Docker image and the wheel ship them.
- A database created by the old `create_all` is stamped at the baseline before upgrading.
- The production tables are empty today, so the migration recreates `containers` and `transfers` instead of altering them, and refuses to run if either table has rows.

## Phases (one PR each)

1. **Migrations:** Alembic, a baseline migration, and the container/transfer key fix.
2. **Persistence:**
   - **2a:** `SqlContainerDataStore`, migration 0003, and `LayoutManager` connecting it for live layouts.
   - **2b:** each transfer's writes in a single transaction.
3. **Per-layout events:** `Storage.layout_id` and the ID in every payload; the `EventSink` interface with commit-time publishing; `InProcessEventSink` with per-layout filtering in the bus and heatmap tracker. The CoopPlatform sink is a follow-on, not part of this phase.
4. **Layout-scoped routes:** port the v1 routers under `/v2/layouts/{id}/…`. The v1 router factories take either a fixed `Storage` or a FastAPI dependency (`routers/dependencies.py`), so v1 and v2 share one implementation of each route. v2's dependency resolves the layout through `LayoutManager` and returns 404 for an unknown or malformed id. Paths keep v1's names (`/transferRequests`). The `409 layout_is_live` guard on generate and simulate arrives with those routes in phase 5.
5. **Simulations:** the copy endpoint, an in-memory registry in `LayoutManager`, the mode guard, and simulate and generate routes that work only on a copy.
6. **UI:** the layout picker offers **Open live** and **Simulate**, and the visualizer runs on whichever layout is selected.

## Out of scope

- Tenant scoping of layouts (rollout Phase 4). The route shape here is chosen so a later `tenant_id` filter only changes `LayoutManager`'s lookups.
- Saving simulations, or turning a simulation into a live layout.
- Deleting the v1 global-storage routes (a follow-up once phase 6 ships).
- `CoopPlatformEventSink` and moving the visualizer's stream to CoopPlatform. That waits on CoopPlatform Spec 33 + Amendment A, and gets its own spec here when that's built.

## Open questions

- **Simulation limits:** cap the number of simulations per layout, and set an idle TTL, so a single-replica service can't run out of memory.

## Test cases

- A live layout's containers, including UoM dimensions, qualifiers and details, survive a `LayoutManager` restart against the same database. (2a)
- A failure partway through a transfer leaves the source location, the destination location and the container exactly as they were before it. (2b)
- A simulation copied with containers starts with the same container placement as its source. Starting the simulator and generating containers leaves the source's rows unchanged (checked by comparing the database before and after).
- `generate` and `simulate/start` against a live layout return `409 layout_is_live`.
- Two layouts reusing the same container ID don't collide.
- An SSE subscriber on layout A gets no events from layout B.
- A rolled-back transfer publishes no events; a committed one publishes them once, after the commit.
- Deleting a live layout cascades to its containers and transfers.
- Alembic upgrades an empty database, and a database created by the old `create_all`, to the same schema.

## Acceptance

- [ ] Phases 1–6 merged; each phase's tests pass on SQLite in CI.
- [ ] Hosted: containers registered on a live layout survive a redeploy.
- [ ] Hosted: running a simulation leaves its source layout's container count and placement unchanged.
