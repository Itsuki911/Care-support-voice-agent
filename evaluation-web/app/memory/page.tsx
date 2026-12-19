import { Brain } from "lucide-react";
import Sidebar from "../sidebar";
import "../observation-list.css";
import "../datasets/datasets.css";

export const metadata = { title: "Memory | Voice Agent Lab" };

const SCHEMAS = [
  { schema: "identity", tables: "users", role: "Canonical user identity & scope root" },
  { schema: "memory", tables: "embedding_profiles, memory_registry, memory_sources, legacy_id_map", role: "Long-term registry, citations, TTL & version CAS" },
  { schema: "conversation", tables: "messages, summaries", role: "Raw transcripts separated from extracted memories" },
  { schema: "runtime", tables: "sessions, state_snapshots, tool_executions, config_snapshots", role: "Logical sessions, owner_epoch & pinned configs" },
  { schema: "queue", tables: "memory_tasks, outbox, operations, user_write_locks", role: "Transactional Outbox, per-user fence locks & DLQ" },
  { schema: "audit", tables: "memory_history, approvals, security_events, reconciliation_issues", role: "Append-only audit, HITL approvals & scope denial logs" },
];

const MEMORY_CLASSES = [
  { kind: "Working", store: "Redis (am:v1:{sid}:working)", ttl: "Session + 24h", policy: "Task state & approved tool refs" },
  { kind: "Short-term", store: "Redis (am:v1:{sid}:short) + PG conversation", ttl: "Session + 24h", policy: "Recent turns window, raw text isolated" },
  { kind: "Episodic", store: "Mem0 OSS + PG memory_registry", ttl: "Policy-based expiry", policy: "Past conversation/event summaries" },
  { kind: "Semantic", store: "Mem0 OSS + PG memory_registry", ttl: "Policy-based / No expiry", policy: "User preferences & persistent facts" },
  { kind: "Procedural", store: "Mem0 OSS + PG memory_registry", ttl: "Approval-gated", policy: "LangGraph interrupt/resume required before write" },
];

export default function MemorySystemPage() {
  return (
    <div className="shell">
      <Sidebar section="memory" />
      <main className="observation-list studio">
        <header>
          <div className="heading">
            <span className="home"><Brain size={22} /></span>
            <div>
              <h1>Agent Memory System</h1>
              <p>Independent FastAPI Memory Gateway · PostgreSQL 6-schema Outbox · Redis Streams (am:v1) · LangGraph PG Checkpointer</p>
            </div>
          </div>
          <div className="studio-header-actions">
            <span className="studio-badge pass">6-Schema Ready</span>
          </div>
        </header>

        <section className="metrics-frameless" aria-label="Memory architecture metrics">
          <div className="metric-plain">
            <div className="label">PG Schemas</div>
            <div className="value">6</div>
          </div>
          <div className="metric-plain">
            <div className="label">Redis Namespace</div>
            <div className="value">am:v1</div>
          </div>
          <div className="metric-plain">
            <div className="label">Update Workers</div>
            <div className="value">1 (Fenced)</div>
          </div>
          <div className="metric-plain">
            <div className="label">Search Fusion</div>
            <div className="value">RRF Hybrid</div>
          </div>
        </section>

        <section className="section-flat">
          <h2>5-Class Memory Taxonomy &amp; Storage Boundaries</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Class</th>
                  <th scope="col">Authoritative Store</th>
                  <th scope="col">Retention / Gate</th>
                  <th scope="col">Usage Policy</th>
                </tr>
              </thead>
              <tbody>
                {MEMORY_CLASSES.map((row) => (
                  <tr key={row.kind}>
                    <td><strong>{row.kind}</strong></td>
                    <td><code>{row.store}</code></td>
                    <td>{row.ttl}</td>
                    <td>{row.policy}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section-flat">
          <h2>PostgreSQL 6-Schema Layout (Alembic <code>0001_six_schema_foundation</code>)</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Schema</th>
                  <th scope="col">Tables</th>
                  <th scope="col">Responsibility</th>
                </tr>
              </thead>
              <tbody>
                {SCHEMAS.map((s) => (
                  <tr key={s.schema}>
                    <td><code>{s.schema}</code></td>
                    <td><code>{s.tables}</code></td>
                    <td>{s.role}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section-flat">
          <h2>Safety &amp; Degradation Guarantees</h2>
          <ul className="studio-history-list">
            <li><span>User Isolation</span><span>Strict <code>X-Authenticated-User-Id</code> verification + composite FK + 0 cross-user leakage</span></li>
            <li><span>Secret Filtering</span><span>LangGraph policy node blocks passwords/tokens/PINs before Mem0 write</span></li>
            <li><span>Timeout Degradation</span><span>Search exceeding deadline returns <code>degraded=true, items=[]</code> without blocking voice turn</span></li>
            <li><span>Crash Recovery</span><span>Transactional Outbox + Redis Streams <code>XAUTOCLAIM</code> + PG <code>user_write_locks</code> fencing</span></li>
          </ul>
        </section>
      </main>
    </div>
  );
}
