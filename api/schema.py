"""
schema.py
─────────
Pydantic models for the Novatra Solar DSS API.

Request  : AnalyseRequest  — maps directly to run_dss.USER_INPUTS shape
Response : AnalyseResponse — typed envelope around the dss_output dict
"""

from typing import Optional, List
from pydantic import BaseModel, Field, field_validator, model_validator


# ── Request ────────────────────────────────────────────────────────────────────

_KNOWN_STATES = {
    "Andhra Pradesh","Arunachal Pradesh","Assam","Bihar","Chandigarh",
    "Chhattisgarh","Delhi","Goa","Gujarat","Haryana","Himachal Pradesh",
    "Jammu & Kashmir","Jharkhand","Karnataka","Kerala","Ladakh","Lakshadweep",
    "Madhya Pradesh","Maharashtra","Manipur","Meghalaya","Mizoram","Nagaland",
    "Odisha","Puducherry","Punjab","Rajasthan","Sikkim","Tamil Nadu","Telangana",
    "Tripura","Uttar Pradesh","Uttarakhand","West Bengal",
    "Andaman & Nicobar Island","Dadra & Nagar Haveli and Daman & Diu",
}

class AnalyseRequest(BaseModel):
    # Location
    state: str = Field(..., example="Tamil Nadu")

    # Household
    monthly_kwh: float  = Field(..., gt=0,   example=400,    description="Monthly electricity consumption (kWh)")
    budget_inr:  float  = Field(..., gt=0,   example=250000, description="Maximum available budget (₹)")

    # Site
    usable_area_sqm:   float           = Field(..., ge=10, le=500, example=32.0,
                                               description="Usable roof area (m²)")
    shading_loss_frac: Optional[float] = Field(None, ge=0.0, le=0.5, example=0.05,
                                               description="Shading loss fraction (0–0.5). "
                                               "Optional — vendor-measured after site assessment. "
                                               "Defaults to 5% if omitted.")

    # Financing — all optional; omit all three for a cash purchase
    loan_amount_inr:   Optional[float] = Field(None, ge=0,       example=100000)
    loan_rate_annual:  Optional[float] = Field(None, ge=0, le=0.30, example=0.085)
    loan_tenure_years: Optional[int]   = Field(None, ge=1, le=30,   example=7)

    @field_validator("state")
    @classmethod
    def state_must_be_known(cls, v):
        if v not in _KNOWN_STATES:
            raise ValueError(f"Unknown state '{v}'. Must be one of the 36 supported Indian states/UTs.")
        return v

    @field_validator("loan_amount_inr")
    @classmethod
    def loan_amount_not_exceed_budget(cls, v, info):
        budget = info.data.get("budget_inr")
        if v is not None and budget is not None and v > budget:
            raise ValueError("loan_amount_inr cannot exceed budget_inr")
        return v

    def to_dss_inputs(self) -> dict:
        """Convert to the dict shape expected by run_dss.run()."""
        inputs = {
            "state":           self.state,
            "monthly_kwh":     self.monthly_kwh,
            "budget_inr":      self.budget_inr,
            "usable_area_sqm": self.usable_area_sqm,
        }
        # shading_loss_frac is optional — omit entirely if not provided so
        # run_dss applies the 5% national default rather than receiving None
        if self.shading_loss_frac is not None:
            inputs["shading_loss_frac"] = self.shading_loss_frac
        if self.loan_amount_inr and self.loan_amount_inr > 0:
            inputs["loan_amount_inr"]   = self.loan_amount_inr
            inputs["loan_rate_annual"]  = self.loan_rate_annual
            inputs["loan_tenure_years"] = self.loan_tenure_years
        return inputs


# ── Response sub-models ────────────────────────────────────────────────────────

class ScenarioOut(BaseModel):
    scenario:         str
    payback_years_15: float | str
    npv_15:           float
    total_savings_15: float
    payback_years_25: float | str
    npv_25:           float
    irr_pct:          float
    total_savings_25: float

class SizingOut(BaseModel):
    panel_tech:       str
    panel_efficiency: float
    num_panels:       int
    panel_wattage_w:  int
    installed_kw:     float
    roof_limited:     bool
    inverter_brand:   str
    inverter_model:   str
    inverter_kw:      float
    dc_ac_ratio:      float

class CostsOut(BaseModel):
    total_before_subsidy: float
    mnre_subsidy:         float
    state_subsidy:        float
    net_cost:             float
    cost_per_kw:          float

class PerformanceOut(BaseModel):
    year1_kwh:         float
    monthly_avg_kwh:   float
    consumption_cover: float
    performance_ratio: float
    capacity_factor:   float

class RiskOut(BaseModel):
    breakeven_tariff_cagr_pct: Optional[float]
    breakeven_note:            str
    cost_overrun: dict
    loan_stress:  dict

class AnalyseResponse(BaseModel):
    viable:      bool
    state:       str
    cluster:     Optional[str]  = None
    sizing:      Optional[SizingOut]     = None
    costs:       Optional[CostsOut]      = None
    performance: Optional[PerformanceOut]= None
    scenarios:   Optional[List[ScenarioOut]] = None
    lcoe_inr_per_kwh:  Optional[float]   = None
    loan_emi_annual:   Optional[float]   = None
    recommendation:    Optional[str]     = None
    warnings:          Optional[List[str]] = None
    risk:              Optional[RiskOut] = None
    reason:            Optional[str]     = None   # populated when viable=False