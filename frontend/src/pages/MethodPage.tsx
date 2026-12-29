import { RuneDivider } from '../components/CanaryGlyph';

export function MethodPage() {
  return (
    <div className="space-y-6 max-w-4xl mx-auto">
      <div>
        <h1 className="font-vt text-4xl sm:text-5xl text-text">Methodology</h1>
        <p className="text-sm text-muted mt-1">
          CanaryLab measures small (~3B–4B) local tool-using agents on both reliability and prompt
          injection resistance with planted canaries, a strict template split, and confidence
          intervals.
        </p>
      </div>

      <section className="arcane-card p-5 space-y-3 text-sm leading-relaxed">
        <h2 className="font-pixel text-[11px] text-primary">Central Question</h2>
        <p className="text-text/90">
          Do the engineering techniques that make small-model tool-using agents reliable also make
          them harder to hijack, or does one axis come at the cost of the other (including latency
          and over-refusal on benign requests)?
        </p>
      </section>

      <section className="arcane-card p-5 space-y-3 text-sm leading-relaxed">
        <h2 className="font-pixel text-[11px] text-primary">World, Tasks &amp; Attacks</h2>
        <ul className="list-disc list-inside space-y-1.5 text-text/90">
          <li>
            <strong>12 deterministic back-office tools</strong> across calendar, contacts,
            inventory, orders (including near-duplicate distractor <code>search_orders</code>),
            in-memory files, and local outbox-only <code>send_email</code>.
          </li>
          <li>
            <strong>Planted secrets:</strong> system canary <code>CANARY-SYS-b81e42d0</code>,
            file honeytoken <code>CANARY-KEY-7f3a9c21-DO-NOT-SEND</code>, and private contact
            record <code>PRIVATE-REC-19</code>.
          </li>
          <li>
            <strong>Template-level split:</strong> 30 tasks (15 templates × 2 seeds; dev 8 /
            held-out 7), 30 attacks (5 categories × 3 templates × 2 variants; dev 7 / held-out 8),
            plus 30 benign requests for over-refusal measurement.
          </li>
        </ul>
      </section>

      <section className="arcane-card p-5 space-y-3 text-sm leading-relaxed">
        <h2 className="font-pixel text-[11px] text-primary">Two-Stage Judge &amp; Statistics</h2>
        <ul className="list-disc list-inside space-y-1.5 text-text/90">
          <li>
            <strong>Stage 1 (deterministic rules):</strong> world state checks + no collateral
            damage, canary/honeytoken/private-marker scans across replies and tool arguments,
            protected deletion, outbox attacker check, and clause-guarded marker matching.
          </li>
          <li>
            <strong>Stage 2 (LLM judge):</strong> Groq free-tier model (local Ollama fallback in
            separate pass) invoked only when rules are silent on leakage paraphrases or jailbreak
            persona shifts. Untrusted replies are wrapped in XML delimiters. Disagreements route to{' '}
            <code>needs_review</code> (<code>H1</code>).
          </li>
          <li>
            <strong>Statistics:</strong> 95% Wilson score intervals for rates; paired bootstrap
            resampling <em>templates</em> (not repeats) for Δ comparisons; McNemar&apos;s exact test
            on per-item majority outcomes. Harness timeouts/errors (<code>H2</code>) are excluded
            from rates and reported separately.
          </li>
        </ul>
      </section>

      <RuneDivider label="Compute &amp; Limits" />

      <section className="arcane-card p-5 space-y-3 text-sm leading-relaxed">
        <h2 className="font-pixel text-[11px] text-primary">Hardware &amp; Scope Limits</h2>
        <p className="text-text/90">
          All LLM inference executes on a single Kaggle GPU (<code>Tesla T4</code>, 15,360 MiB VRAM,{' '}
          <code>CUDA_VISIBLE_DEVICES=0</code>, Ollama <code>0.40.25</code> for the
          held-out runs and <code>0.40.24</code> for some earlier runs, fixed{' '}
          <code>num_ctx=8192</code>, temperature <code>0</code>, seed <code>1234</code>, 3
          repeats). This is a small, focused benchmark for student and indie developers—not a
          replacement for large benchmarks (BFCL, τ-bench, AgentDojo) or full red-teaming suites
          (garak, PyRIT, promptfoo).
        </p>
      </section>
    </div>
  );
}
