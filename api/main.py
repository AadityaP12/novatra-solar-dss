"""
main.py
───────
Novatra Solar DSS — FastAPI backend.

One endpoint: POST /api/analyse
Receives household inputs, calls run_dss.run(), returns structured JSON.

Run with:
    uvicorn api.main:app --reload --port 8000

(from C:/FOAI_novatra/ — so engines/ is on the path)
"""

import sys
from pathlib import Path

# ── Path setup ─────────────────────────────────────────────────────────────────
# Ensure engines/ and api/ are importable from wherever uvicorn is launched.
ROOT       = Path(__file__).parent.parent          # C:/FOAI_novatra/
ENGINE_DIR = ROOT / "engines"
API_DIR    = Path(__file__).parent                 # C:/FOAI_novatra/api/
sys.path.insert(0, str(ENGINE_DIR))
sys.path.insert(0, str(API_DIR))

# ── Imports ────────────────────────────────────────────────────────────────────
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

import run_dss
from schema import AnalyseRequest, AnalyseResponse


# ── App ────────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Novatra Solar DSS",
    description="Household rooftop solar investment decision support system.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:5174"],   # Vite dev server
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    """Quick liveness check — useful for confirming the server is up."""
    return {"status": "ok"}


@app.post("/api/analyse", response_model=AnalyseResponse)
def analyse(request: AnalyseRequest):
    """
    Run the full solar DSS pipeline for the given household.

    Calls run_dss.run() with the validated inputs and shapes the output
    into a typed response. No business logic lives here — all calculations
    are in the engine layer.
    """
    try:
        result = run_dss.run(request.to_dss_inputs())
    except FileNotFoundError as e:
        # Upstream data files missing — tell the user which prep script to run
        raise HTTPException(status_code=503, detail=str(e))
    except ValueError as e:
        # Bad input that slipped past Pydantic (e.g. unknown state name)
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline error: {e}")

    # ── Not viable (e.g. roof too small) ──────────────────────────────────────
    if not result.get("viable", True):
        return AnalyseResponse(
            viable=False,
            state=request.state,
            reason=result.get("reason", "System not viable."),
        )

    # ── Shape the response ────────────────────────────────────────────────────
    sizing_raw = result["sizing"]
    roi_raw    = result["roi"]

    return AnalyseResponse(
        viable=True,
        state=result["state"],
        cluster=result.get("cluster"),

        sizing=sizing_raw["sizing"],
        costs=sizing_raw["costs"],
        performance=sizing_raw["performance"],

        scenarios=roi_raw["scenarios"],
        lcoe_inr_per_kwh=roi_raw["lcoe_inr_per_kwh"],
        loan_emi_annual=roi_raw["loan_emi_annual"],
        recommendation=roi_raw["recommendation"],
        warnings=roi_raw.get("warnings", []),
        risk=roi_raw.get("risk"),
    )