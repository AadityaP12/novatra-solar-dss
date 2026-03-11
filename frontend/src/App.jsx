import { useState } from "react";

// ── Constants ──────────────────────────────────────────────────────────────────

const API_URL = "http://localhost:8001/api/analyse";

const STATES = [
  "Andhra Pradesh","Arunachal Pradesh","Assam","Bihar","Chandigarh",
  "Chhattisgarh","Delhi","Goa","Gujarat","Haryana","Himachal Pradesh",
  "Jammu & Kashmir","Jharkhand","Karnataka","Kerala","Ladakh","Lakshadweep",
  "Madhya Pradesh","Maharashtra","Manipur","Meghalaya","Mizoram","Nagaland",
  "Odisha","Puducherry","Punjab","Rajasthan","Sikkim","Tamil Nadu","Telangana",
  "Tripura","Uttar Pradesh","Uttarakhand","West Bengal",
];

// ── Helpers ────────────────────────────────────────────────────────────────────

const fmt = (n) =>
  typeof n === "number"
    ? "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 0 })
    : n;

const fmtKwh = (n) =>
  typeof n === "number" ? n.toLocaleString("en-IN", { maximumFractionDigits: 0 }) + " kWh" : n;

const paybackStr = (v) =>
  v === "not_achievable" ? "Not achievable" : typeof v === "number" ? `${v.toFixed(1)} yr` : v;

const npvColor = (v) => {
  if (typeof v !== "number") return "#888";
  return v >= 0 ? "#16a34a" : "#dc2626";
};

const scenarioLabel = { pessimistic: "Pessimistic", base: "Base", optimistic: "Optimistic" };
const scenarioDot   = { pessimistic: "#f97316", base: "#2563eb", optimistic: "#16a34a" };

// ── Styles (CSS-in-JS object map) ──────────────────────────────────────────────

const S = {
  // Page shell
  page: {
    minHeight: "100vh",
    background: "#fafaf9",
    fontFamily: "'DM Sans', 'Helvetica Neue', sans-serif",
    color: "#1c1917",
  },
  // Narrow centred column
  container: {
    maxWidth: 640,
    margin: "0 auto",
    padding: "48px 24px 80px",
  },

  // ── Form page ──
  logo: {
    fontSize: 13,
    fontWeight: 600,
    letterSpacing: "0.12em",
    textTransform: "uppercase",
    color: "#a8a29e",
    marginBottom: 48,
  },
  h1: {
    fontSize: 32,
    fontWeight: 700,
    lineHeight: 1.2,
    marginBottom: 8,
    letterSpacing: "-0.02em",
  },
  subtitle: {
    fontSize: 15,
    color: "#78716c",
    marginBottom: 48,
    lineHeight: 1.6,
  },

  // Field groups
  fieldGroup: {
    marginBottom: 32,
  },
  groupLabel: {
    fontSize: 11,
    fontWeight: 700,
    letterSpacing: "0.1em",
    textTransform: "uppercase",
    color: "#a8a29e",
    marginBottom: 16,
  },
  row: {
    display: "grid",
    gridTemplateColumns: "1fr 1fr",
    gap: 16,
  },
  field: {
    display: "flex",
    flexDirection: "column",
    gap: 6,
  },
  label: {
    fontSize: 13,
    fontWeight: 500,
    color: "#57534e",
  },
  input: {
    height: 42,
    padding: "0 12px",
    border: "1.5px solid #e7e5e4",
    borderRadius: 8,
    fontSize: 15,
    background: "#fff",
    color: "#1c1917",
    outline: "none",
    transition: "border-color 0.15s",
    width: "100%",
    boxSizing: "border-box",
  },
  select: {
    height: 42,
    padding: "0 12px",
    border: "1.5px solid #e7e5e4",
    borderRadius: 8,
    fontSize: 15,
    background: "#fff",
    color: "#1c1917",
    outline: "none",
    width: "100%",
    boxSizing: "border-box",
    appearance: "none",
    cursor: "pointer",
  },
  hint: {
    fontSize: 12,
    color: "#a8a29e",
    marginTop: 2,
  },

  // Loan toggle
  toggleRow: {
    display: "flex",
    alignItems: "center",
    gap: 10,
    cursor: "pointer",
    userSelect: "none",
    marginBottom: 20,
  },
  toggleBox: (active) => ({
    width: 38,
    height: 22,
    borderRadius: 11,
    background: active ? "#1c1917" : "#e7e5e4",
    position: "relative",
    transition: "background 0.2s",
    flexShrink: 0,
  }),
  toggleThumb: (active) => ({
    position: "absolute",
    top: 3,
    left: active ? 19 : 3,
    width: 16,
    height: 16,
    borderRadius: "50%",
    background: "#fff",
    transition: "left 0.2s",
  }),
  toggleLabel: {
    fontSize: 14,
    fontWeight: 500,
    color: "#44403c",
  },

  // Submit button
  btn: (loading) => ({
    width: "100%",
    height: 48,
    background: loading ? "#a8a29e" : "#1c1917",
    color: "#fff",
    border: "none",
    borderRadius: 10,
    fontSize: 15,
    fontWeight: 600,
    cursor: loading ? "not-allowed" : "pointer",
    marginTop: 8,
    letterSpacing: "0.01em",
    transition: "background 0.15s",
  }),

  // Error
  error: {
    background: "#fef2f2",
    border: "1px solid #fecaca",
    borderRadius: 8,
    padding: "12px 16px",
    fontSize: 13,
    color: "#dc2626",
    marginBottom: 24,
  },

  // ── Results page ──
  backBtn: {
    display: "inline-flex",
    alignItems: "center",
    gap: 6,
    fontSize: 13,
    fontWeight: 500,
    color: "#78716c",
    background: "none",
    border: "none",
    cursor: "pointer",
    padding: 0,
    marginBottom: 40,
  },

  // Verdict banner
  verdict: (rec) => {
    const isGood = rec && (rec.includes("BUY") || rec.includes("STRONG"));
    const isWarn = rec && rec.includes("CONDITIONAL");
    const bg     = isGood ? "#f0fdf4" : isWarn ? "#fffbeb" : "#fef2f2";
    const border = isGood ? "#bbf7d0" : isWarn ? "#fde68a" : "#fecaca";
    const text   = isGood ? "#15803d"  : isWarn ? "#92400e" : "#991b1b";
    return { background: bg, border: `1.5px solid ${border}`, borderRadius: 10,
             padding: "16px 20px", marginBottom: 32, color: text,
             fontSize: 14, fontWeight: 500, lineHeight: 1.5 };
  },

  // Section heading
  sectionTitle: {
    fontSize: 11,
    fontWeight: 700,
    letterSpacing: "0.1em",
    textTransform: "uppercase",
    color: "#a8a29e",
    marginBottom: 16,
    marginTop: 40,
  },

  // Key metrics row
  metricsGrid: {
    display: "grid",
    gridTemplateColumns: "1fr 1fr 1fr",
    gap: 12,
    marginBottom: 4,
  },
  metricCard: {
    background: "#fff",
    border: "1.5px solid #e7e5e4",
    borderRadius: 10,
    padding: "16px 18px",
  },
  metricLabel: {
    fontSize: 11,
    color: "#a8a29e",
    fontWeight: 500,
    marginBottom: 6,
    textTransform: "uppercase",
    letterSpacing: "0.06em",
  },
  metricValue: {
    fontSize: 22,
    fontWeight: 700,
    letterSpacing: "-0.02em",
    color: "#1c1917",
  },
  metricSub: {
    fontSize: 11,
    color: "#a8a29e",
    marginTop: 3,
  },

  // Scenario table
  table: {
    width: "100%",
    borderCollapse: "collapse",
    fontSize: 13,
  },
  th: {
    textAlign: "left",
    padding: "8px 12px",
    fontSize: 11,
    fontWeight: 600,
    color: "#a8a29e",
    letterSpacing: "0.06em",
    textTransform: "uppercase",
    borderBottom: "1.5px solid #e7e5e4",
  },
  td: {
    padding: "12px 12px",
    borderBottom: "1px solid #f5f5f4",
    color: "#1c1917",
  },

  // Risk indicators
  riskRow: {
    display: "flex",
    alignItems: "flex-start",
    gap: 10,
    padding: "12px 0",
    borderBottom: "1px solid #f5f5f4",
    fontSize: 13,
    lineHeight: 1.5,
  },
  riskIcon: {
    fontSize: 15,
    flexShrink: 0,
    marginTop: 1,
  },

  // Warnings
  warnItem: {
    display: "flex",
    gap: 10,
    padding: "10px 0",
    fontSize: 13,
    color: "#92400e",
    lineHeight: 1.5,
    borderBottom: "1px solid #fef3c7",
  },

  // System details
  detailGrid: {
    display: "grid",
    gridTemplateColumns: "1fr 1fr",
    gap: 0,
  },
  detailRow: {
    display: "flex",
    justifyContent: "space-between",
    padding: "10px 0",
    borderBottom: "1px solid #f5f5f4",
    fontSize: 13,
  },
  detailKey: { color: "#78716c" },
  detailVal: { fontWeight: 500 },
};

// ── Input Form ─────────────────────────────────────────────────────────────────

function Field({ label, hint, children }) {
  return (
    <div style={S.field}>
      <label style={S.label}>{label}</label>
      {children}
      {hint && <span style={S.hint}>{hint}</span>}
    </div>
  );
}

function InputForm({ onResult, notViableReason, onClearNotViable }) {
  const [form, setForm] = useState({
    state: "Tamil Nadu",
    monthly_kwh: "",
    budget_inr: "",
    usable_area_sqm: "",
    loan_amount_inr: "",
    loan_rate_annual: "",
    loan_tenure_years: "",
    shading_loss_frac: "",   // optional — vendor-measured, blank = use default 5%
  });
  const [loanOn,     setLoanOn]     = useState(false);
  const [advancedOn, setAdvancedOn] = useState(false);  // vendor-measured shading
  const [loading, setLoading] = useState(false);
  const [error, setError]     = useState(null);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const handleSubmit = async () => {
    setError(null);

    // ── Client-side validation ─────────────────────────────────
    const missing = [];
    if (!form.monthly_kwh || Number(form.monthly_kwh) <= 0)
      missing.push("Monthly consumption (kWh)");
    if (!form.budget_inr || Number(form.budget_inr) <= 0)
      missing.push("Maximum budget (₹)");
    if (!form.usable_area_sqm || Number(form.usable_area_sqm) < 10)
      missing.push("Usable roof area (min 10 m²)");
    if (loanOn) {
      if (!form.loan_amount_inr || Number(form.loan_amount_inr) <= 0)
        missing.push("Loan amount");
      if (!form.loan_rate_annual || Number(form.loan_rate_annual) <= 0)
        missing.push("Interest rate");
      if (!form.loan_tenure_years || Number(form.loan_tenure_years) < 1)
        missing.push("Loan tenure");
    }
    if (missing.length > 0) {
      setError("Please fill in: " + missing.join(", ") + ".");
      return;
    }

    setLoading(true);
    try {
      const body = {
        state:             form.state,
        monthly_kwh:       Number(form.monthly_kwh),
        budget_inr:        Number(form.budget_inr),
        usable_area_sqm:   Number(form.usable_area_sqm),
      };
      // shading_loss_frac is optional — only send if the user has a vendor measurement
      if (advancedOn && form.shading_loss_frac !== "") {
        body.shading_loss_frac = Number(form.shading_loss_frac);
      }
      if (loanOn && form.loan_amount_inr) {
        body.loan_amount_inr   = Number(form.loan_amount_inr);
        body.loan_rate_annual  = Number(form.loan_rate_annual);
        body.loan_tenure_years = Number(form.loan_tenure_years);
      }

      const res = await fetch(API_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });

      const data = await res.json();
      if (!res.ok) {
        // FastAPI 422s return detail as a list of Pydantic error objects
        // e.g. [{type, loc, msg, input, ctx}, ...]
        // Render the first meaningful message rather than crashing React with an object
        let errMsg = "Something went wrong.";
        if (data.detail) {
          if (typeof data.detail === "string") {
            errMsg = data.detail;
          } else if (Array.isArray(data.detail)) {
            // Pydantic v2 validation errors — extract the human-readable msg + field location
            errMsg = data.detail
              .map((e) => `${e.loc?.slice(1).join(" → ") || "field"}: ${e.msg}`)
              .join(" | ");
          } else {
            errMsg = JSON.stringify(data.detail);
          }
        }
        setError(errMsg);
      } else {
        onResult(data);
      }
    } catch {
      setError("Could not reach the server. Is the API running?");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={S.page}>
      <div style={S.container}>
        <div style={S.logo}>Novatra Solar</div>

        <h1 style={S.h1}>Is solar right<br />for your home?</h1>
        <p style={S.subtitle}>
          Enter your details and get a data-driven investment analysis
          in seconds — powered by real tariff forecasts and MNRE data.
        </p>

        {error && <div style={S.error}>{error}</div>}

        {notViableReason && (
          <div style={{
            background: "#fef2f2", border: "1px solid #fecaca", borderRadius: 8,
            padding: "12px 16px", fontSize: 13, color: "#991b1b", marginBottom: 24,
            lineHeight: 1.5,
          }}>
            <strong>System not viable:</strong> {notViableReason}
            <br />
            <span style={{ color: "#78716c" }}>
              Try increasing your roof area or budget, or check that your state is supported.
            </span>
            <button
              onClick={onClearNotViable}
              style={{ marginLeft: 12, fontSize: 12, color: "#dc2626",
                       background: "none", border: "none", cursor: "pointer", textDecoration: "underline" }}
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Location */}
        <div style={S.fieldGroup}>
          <div style={S.groupLabel}>Location</div>
          <Field label="State">
            <select
              style={S.select}
              value={form.state}
              onChange={set("state")}
            >
              {STATES.map((s) => <option key={s}>{s}</option>)}
            </select>
          </Field>
        </div>

        {/* Household */}
        <div style={S.fieldGroup}>
          <div style={S.groupLabel}>Household</div>
          <div style={S.row}>
            <Field label="Monthly consumption" hint="In kWh — check your electricity bill">
              <input
                style={S.input} type="number" placeholder="e.g. 400"
                value={form.monthly_kwh} onChange={set("monthly_kwh")}
              />
            </Field>
            <Field label="Maximum budget" hint="In ₹ — before subsidies">
              <input
                style={S.input} type="number" placeholder="e.g. 250000"
                value={form.budget_inr} onChange={set("budget_inr")}
              />
            </Field>
          </div>
        </div>

        {/* Site */}
        <div style={S.fieldGroup}>
          <div style={S.groupLabel}>Roof / Site</div>
          <div style={S.row}>
            <Field label="Usable roof area" hint="Your rough estimate in m² — vendor will confirm later">
              <input
                style={S.input} type="number" placeholder="e.g. 32"
                value={form.usable_area_sqm} onChange={set("usable_area_sqm")}
              />
            </Field>
          </div>

          {/* Optional: vendor-measured shading — shown after site assessment */}
          <div style={{ marginTop: 16 }}>
            <div style={S.toggleRow} onClick={() => setAdvancedOn((v) => !v)}>
              <div style={S.toggleBox(advancedOn)}>
                <div style={S.toggleThumb(advancedOn)} />
              </div>
              <span style={S.toggleLabel}>I have a vendor shading measurement</span>
            </div>
            {advancedOn && (
              <Field
                label="Shading loss fraction"
                hint="Provided by vendor after site visit · 0 = no shade, 0.3 = heavy shade · Default if omitted: 5%"
              >
                <input
                  style={S.input} type="number" step="0.01" placeholder="e.g. 0.05"
                  value={form.shading_loss_frac} onChange={set("shading_loss_frac")}
                />
              </Field>
            )}
          </div>
        </div>

        {/* Loan toggle */}
        <div style={S.fieldGroup}>
          <div style={S.groupLabel}>Financing</div>
          <div style={S.toggleRow} onClick={() => setLoanOn((v) => !v)}>
            <div style={S.toggleBox(loanOn)}>
              <div style={S.toggleThumb(loanOn)} />
            </div>
            <span style={S.toggleLabel}>I want to finance this with a loan</span>
          </div>

          {loanOn && (
            <div style={S.row}>
              <Field label="Loan amount" hint="In ₹">
                <input
                  style={S.input} type="number" placeholder="e.g. 100000"
                  value={form.loan_amount_inr} onChange={set("loan_amount_inr")}
                />
              </Field>
              <Field label="Interest rate" hint="Annual rate, e.g. 0.085 for 8.5%">
                <input
                  style={S.input} type="number" step="0.001" placeholder="e.g. 0.085"
                  value={form.loan_rate_annual} onChange={set("loan_rate_annual")}
                />
              </Field>
              <Field label="Loan tenure" hint="Years">
                <input
                  style={S.input} type="number" placeholder="e.g. 7"
                  value={form.loan_tenure_years} onChange={set("loan_tenure_years")}
                />
              </Field>
            </div>
          )}
        </div>

        <button style={S.btn(loading)} onClick={handleSubmit} disabled={loading}>
          {loading ? "Analysing…" : "Run analysis →"}
        </button>
      </div>
    </div>
  );
}

// ── Results Panel ──────────────────────────────────────────────────────────────

function ResultsPanel({ data, onBack }) {
  // Guard: if critical fields are missing the API returned something unexpected
  if (!data || !data.sizing || !data.scenarios) {
    return (
      <div style={S.page}>
        <div style={S.container}>
          <button style={S.backBtn} onClick={onBack}>← Back to form</button>
          <div style={{ color: "#dc2626", fontSize: 14, marginTop: 32 }}>
            Unexpected response from server — missing required fields.
            Please go back and try again.
          </div>
        </div>
      </div>
    );
  }

  const { sizing, costs, performance, scenarios, lcoe_inr_per_kwh,
          loan_emi_annual, recommendation, warnings, risk, cluster } = data;

  const base = scenarios?.find((s) => s.scenario === "base");

  return (
    <div style={S.page}>
      <div style={S.container}>

        {/* Back */}
        <button style={S.backBtn} onClick={onBack}>
          ← Back to form
        </button>

        {/* Header */}
        <div style={S.logo}>Novatra Solar — {data.state}</div>
        <h1 style={S.h1}>Your solar<br />analysis</h1>

        {/* Verdict */}
        {recommendation && (
          <div style={S.verdict(recommendation)}>{recommendation}</div>
        )}

        {/* Key metrics */}
        <div style={S.sectionTitle}>Key Numbers</div>
        <div style={S.metricsGrid}>
          <div style={S.metricCard}>
            <div style={S.metricLabel}>Net Cost</div>
            <div style={S.metricValue}>{fmt(costs?.net_cost)}</div>
            <div style={S.metricSub}>after all subsidies</div>
          </div>
          <div style={S.metricCard}>
            <div style={S.metricLabel}>Payback</div>
            <div style={S.metricValue}>{paybackStr(base?.payback_years_25)}</div>
            <div style={S.metricSub}>base scenario, 25yr</div>
          </div>
          <div style={S.metricCard}>
            <div style={S.metricLabel}>LCOE</div>
            <div style={S.metricValue}>
              {lcoe_inr_per_kwh != null ? `₹${lcoe_inr_per_kwh.toFixed(2)}` : "—"}
            </div>
            <div style={S.metricSub}>per kWh (lifetime)</div>
          </div>
        </div>

        {loan_emi_annual > 0 && (
          <div style={{ fontSize: 13, color: "#78716c", marginTop: 10 }}>
            EMI &nbsp;
            <strong style={{ color: "#1c1917" }}>{fmt(loan_emi_annual)}/yr</strong>
            &nbsp; ({fmt(Math.round(loan_emi_annual / 12))}/mo)
          </div>
        )}

        {/* Scenario table — 25yr */}
        <div style={S.sectionTitle}>25-Year Scenarios</div>
        <table style={S.table}>
          <thead>
            <tr>
              <th style={S.th}>Scenario</th>
              <th style={{ ...S.th, textAlign: "right" }}>Payback</th>
              <th style={{ ...S.th, textAlign: "right" }}>NPV</th>
              <th style={{ ...S.th, textAlign: "right" }}>IRR</th>
              <th style={{ ...S.th, textAlign: "right" }}>Net Savings</th>
            </tr>
          </thead>
          <tbody>
            {scenarios?.map((s) => (
              <tr key={s.scenario}>
                <td style={S.td}>
                  <span style={{
                    display: "inline-block", width: 8, height: 8, borderRadius: "50%",
                    background: scenarioDot[s.scenario], marginRight: 8,
                  }} />
                  {scenarioLabel[s.scenario]}
                </td>
                <td style={{ ...S.td, textAlign: "right" }}>{paybackStr(s.payback_years_25)}</td>
                <td style={{ ...S.td, textAlign: "right", color: npvColor(s.npv_25), fontWeight: 500 }}>
                  {fmt(s.npv_25)}
                </td>
                <td style={{ ...S.td, textAlign: "right" }}>{s.irr_pct?.toFixed(1)}%</td>
                <td style={{ ...S.td, textAlign: "right" }}>{fmt(s.total_savings_25)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div style={{ fontSize: 12, color: "#a8a29e", marginTop: 8 }}>
          Years 1–15: ML tariff forecast · Years 16–25: Cluster {cluster} CAGR extension
        </div>

        {/* Risk indicators */}
        {risk && (
          <>
            <div style={S.sectionTitle}>Risk Indicators</div>
            <div>
              <div style={S.riskRow}>
                <span style={S.riskIcon}>
                  {risk.breakeven_tariff_cagr_pct !== null ? "✓" : "⚠"}
                </span>
                <span>
                  <strong>Breakeven tariff growth: </strong>
                  {risk.breakeven_tariff_cagr_pct !== null
                    ? `${risk.breakeven_tariff_cagr_pct.toFixed(1)}%/yr — `
                    : ""}
                  {risk.breakeven_note}
                </span>
              </div>
              <div style={S.riskRow}>
                <span style={S.riskIcon}>{risk.cost_overrun?.exceeds_budget ? "⚠" : "✓"}</span>
                <span>
                  <strong>Cost overrun (+12%): </strong>
                  Stressed cost {fmt(risk.cost_overrun?.stressed_cost_inr)}
                  {risk.cost_overrun?.exceeds_budget
                    ? ` — exceeds budget by ${fmt(risk.cost_overrun?.budget_shortfall_inr)}`
                    : " — stays within budget"}
                </span>
              </div>
              {risk.loan_stress?.loan_present && (
                <div style={S.riskRow}>
                  <span style={S.riskIcon}>{risk.loan_stress?.stressed_emi_flag ? "⚠" : "✓"}</span>
                  <span>
                    <strong>Loan stress (+2pp rate): </strong>
                    {risk.loan_stress?.note}
                  </span>
                </div>
              )}
            </div>
          </>
        )}

        {/* Warnings */}
        {warnings?.length > 0 && (
          <>
            <div style={S.sectionTitle}>Warnings</div>
            <div style={{ background: "#fffbeb", borderRadius: 10, padding: "4px 16px" }}>
              {warnings.map((w, i) => (
                <div key={i} style={S.warnItem}>
                  <span>⚠</span><span>{w}</span>
                </div>
              ))}
            </div>
          </>
        )}

        {/* System details */}
        <div style={S.sectionTitle}>System Details</div>
        <div>
          {[
            ["Technology",    `${sizing?.panel_tech} · ${sizing?.panel_efficiency}% efficiency`],
            ["Installed",     `${sizing?.installed_kw} kW  (${sizing?.num_panels} × ${sizing?.panel_wattage_w}W panels)`],
            ["Inverter",      `${sizing?.inverter_brand} ${sizing?.inverter_model} · ${sizing?.inverter_kw} kW`],
            ["Roof limited",  sizing?.roof_limited ? "Yes — system smaller than ideal" : "No"],
            ["Year-1 output", fmtKwh(performance?.year1_kwh) + "/yr"],
            ["Consumption covered", `${performance?.consumption_cover?.toFixed(0)}%`],
            ["Performance ratio",   `${(performance?.performance_ratio * 100)?.toFixed(1)}%`],
          ].map(([k, v]) => (
            <div key={k} style={S.detailRow}>
              <span style={S.detailKey}>{k}</span>
              <span style={S.detailVal}>{v}</span>
            </div>
          ))}
        </div>

        {/* Cost breakdown */}
        <div style={S.sectionTitle}>Cost Breakdown</div>
        <div>
          {[
            ["Before subsidy",  fmt(costs?.total_before_subsidy)],
            ["MNRE subsidy",   `− ${fmt(costs?.mnre_subsidy)}`],
            ["State subsidy",  `− ${fmt(costs?.state_subsidy)}`],
            ["Net cost",        fmt(costs?.net_cost)],
            ["Cost per kW",     fmt(costs?.cost_per_kw)],
          ].map(([k, v], i) => (
            <div key={k} style={{
              ...S.detailRow,
              ...(i === 3 ? { fontWeight: 700, fontSize: 15, borderTop: "1.5px solid #e7e5e4" } : {}),
            }}>
              <span style={i === 3 ? {} : S.detailKey}>{k}</span>
              <span>{v}</span>
            </div>
          ))}
        </div>

        <div style={{ marginTop: 48, fontSize: 12, color: "#a8a29e", lineHeight: 1.6 }}>
          Analysis powered by ML tariff forecasting (CEA data, 2012–2025) and
          MNRE ALMM certified module data. All projections are estimates —
          consult a certified installer before making a decision.
        </div>

      </div>
    </div>
  );
}

// ── App root ───────────────────────────────────────────────────────────────────

export default function App() {
  const [result, setResult] = useState(null);

  const handleResult = (data) => {
    // viable:false means roof too small or system not feasible — show error on form
    // rather than trying to render a blank ResultsPanel
    if (!data.viable) {
      // Surface the reason back to the form as an error — don't navigate away
      setResult({ __notViable: true, reason: data.reason || "System not viable for this configuration." });
      return;
    }
    setResult(data);
  };

  if (result && !result.__notViable) {
    return <ResultsPanel data={result} onBack={() => setResult(null)} />;
  }
  return (
    <InputForm
      onResult={handleResult}
      notViableReason={result?.__notViable ? result.reason : null}
      onClearNotViable={() => setResult(null)}
    />
  );
}