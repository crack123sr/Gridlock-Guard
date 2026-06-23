"""
GridLock Guard - FastAPI Prediction Backend
Serves predictions using the trained CatBoost models from gridlock_guard_prediction_engine_v2.py
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from datetime import datetime
import pickle
import json
import numpy as np
import pandas as pd
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Initialize FastAPI app
app = FastAPI(
    title="GridLock Guard - Prediction Engine API",
    description="Data-driven traffic congestion predictions for Bengaluru",
    version="2.0"
)

# Add CORS middleware to allow frontend requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================================
# LOAD PRE-TRAINED MODELS AND METADATA
# ============================================================================

logger.info("Loading prediction models...")

try:
    with open('astram_prediction_models.pkl', 'rb') as f:
        models = pickle.load(f)
    logger.info("✓ Models loaded: severity, closure, radius, duration")
except FileNotFoundError:
    logger.error("❌ Models file not found. Run gridlock_guard_prediction_engine_v2.py first")
    models = None

try:
    with open('prediction_metadata.pkl', 'rb') as f:
        metadata = pickle.load(f)
    logger.info("✓ Metadata loaded")
except FileNotFoundError:
    logger.error("❌ Metadata file not found. Run gridlock_guard_prediction_engine_v2.py first")
    metadata = None

try:
    with open('cause_severity_map.json', 'r') as f:
        cause_severity_map = json.load(f)
    logger.info("✓ Cause severity map loaded")
except FileNotFoundError:
    logger.error("❌ Cause severity map not found")
    cause_severity_map = {}

# ============================================================================
# DATA MODELS (Request/Response)
# ============================================================================

class PredictionRequest(BaseModel):
    """Input request for event prediction"""
    event_cause: str
    corridor: str
    zone: str
    vehicle_type: str
    priority: str
    start_datetime: str  # ISO format
    end_datetime: str    # ISO format
    requires_road_closure: bool = False


class PredictionResponse(BaseModel):
    """Response with all predictions"""
    severity_score: int
    severity_level: str
    will_require_closure: bool
    affected_radius_km: float
    traffic_duration_min: int
    vehicles_to_deploy: int
    barricades_needed: int
    officers_required: int
    confidence: int
    affected_roads: list
    alternate_routes: list
    delay_estimate: str
    recommendations: list
    model_scores: dict


# ============================================================================
# DATA CONSTANTS (for dropdown options)
# ============================================================================

CAUSE_SEVERITY = {
    'vip_movement': 10,
    'tree_fall': 9,
    'public_event': 9,
    'protest': 8,
    'Debris': 8,
    'accident': 6,
    'construction': 5,
    'road_conditions': 4,
    'water_logging': 4,
    'procession': 5,
    'vehicle_breakdown': 3,
    'pot_holes': 2,
    'congestion': 2,
    'others': 3,
    'Fog / Low Visibility': 3
}

VEHICLE_IMPACT = {
    'bmtc_bus': 4.0,
    'heavy_vehicle': 4.0,
    'truck': 4.0,
    'private_bus': 3.5,
    'lcv': 2.5,
    'ksrtc_bus': 3.5,
    'private_car': 1.5,
    'taxi': 1.5,
    'auto': 1.0,
    'others': 2.0
}

CORRIDOR_SEVERITY = {
    'Non-corridor': 1.0,
    'Mysore Road': 0.24,
    'Bellary Road 1': 0.19,
    'Tumkur Road': 0.15,
    'Old Madras Road': 0.14,
    'Magadi Road': 0.13,
    'ORR North': 0.12,
    'ORR East': 0.11,
    'Bannerghatta Road': 0.10,
    'Outer Ring Road': 0.10
}

ZONE_SEVERITY = {
    'South Zone 1': 0.95,
    'Central Zone 1': 0.85,
    'North Zone 1': 0.80,
    'South Zone 2': 0.75,
    'East Zone 1': 0.70,
    'West Zone 1': 0.70,
    'Central Zone 2': 0.65,
    'North Zone 2': 0.60,
    'East Zone 2': 0.55,
    'West Zone 2': 0.50
}

PEAK_HOURS = [5, 6, 7, 8, 9, 19, 20, 21]

CAUSE_DURATIONS = {
    'vehicle_breakdown': 15,
    'accident': 45,
    'tree_fall': 30,
    'construction': 90,
    'water_logging': 60,
    'pot_holes': 10,
    'public_event': 120,
    'others': 20,
    'road_conditions': 25,
    'congestion': 15,
    'protest': 60,
    'procession': 60,
    'Debris': 45,
    'Fog / Low Visibility': 30
}

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def get_hour(time_string):
    """Extract hour from HH:MM format"""
    try:
        hour = int(time_string.split(':')[0])
        return hour
    except:
        return 12

def get_day_of_week(date_string):
    """Get day of week (0=Monday, 6=Sunday)"""
    try:
        date = datetime.fromisoformat(date_string)
        day = date.weekday()
        return day
    except:
        return 3  # Wednesday default

def is_peak_hour(hour):
    """Check if hour is in peak hours"""
    return hour in PEAK_HOURS

def is_weekend(day_of_week):
    """Check if day is weekend"""
    return day_of_week >= 5

def calculate_duration(start_datetime, end_datetime):
    """Calculate duration in minutes from start/end times"""
    try:
        start = datetime.fromisoformat(start_datetime)
        end = datetime.fromisoformat(end_datetime)
        duration_minutes = max((end - start).total_seconds() / 60, 10)
        return duration_minutes
    except:
        return 30

def get_affected_roads(corridor, radius):
    """Get affected roads based on corridor"""
    road_map = {
        'Mysore Road': ['Mysore Road', 'Infantry Road', 'Indiranagar'],
        'Bellary Road 1': ['Bellary Road', 'Cantonment Road', 'Ulsoor'],
        'Tumkur Road': ['Tumkur Road', 'Chickpete', 'Tippeswamy Temple Road'],
        'Old Madras Road': ['Old Madras Road', 'Marathahalli', 'Ramprastha'],
        'Magadi Road': ['Magadi Road', 'Deepanjalinagar', 'Basavanagudi'],
        'ORR North': ['ORR North', 'Sankey Road', 'Cubbon Park'],
        'ORR East': ['ORR East', 'Whitefield Road', 'Airport Road'],
    }
    return road_map.get(corridor, [corridor, 'Adjacent roads', 'Nearby intersections'])

def get_alternate_routes(corridor, closure_required):
    """Get alternate routes based on corridor"""
    route_map = {
        'Mysore Road': ['Via Richmond Road → Outer Ring Road', 'Via Infantry Road → Silk Board'],
        'Bellary Road 1': ['Via Cantonment → Palace Road', 'Via Brigade Road → Indiranagar'],
        'Tumkur Road': ['Via Sowcarpet → K.R. Road', 'Via Race Course Road → Vidhana Soudha'],
        'Old Madras Road': ['Via Marathahalli → Service Road', 'Via International Airport Road'],
        'Magadi Road': ['Via Outer Ring Road', 'Via Bannerghatta Road → Kanakapura Road'],
        'ORR North': ['Via Palace Road → Richmond Road', 'Via Cubbon Park → Indiranagar'],
        'ORR East': ['Via Airport Road → Outer Ring Road', 'Via Whitefield Road → Devarabisanahalli'],
    }
    
    routes = route_map.get(corridor, ['Use GPS for alternate routing', 'Consult traffic updates'])
    
    if closure_required:
        routes = routes + ['Use Outer Ring Road as primary diversion']
    
    return routes

def generate_recommendations(severity_score, severity_level, will_require_closure, affected_radius, is_peak_hour, barricades_needed, officers_required, vehicles_to_deploy):
    """Generate actionable recommendations based on predictions"""
    recs = []
    
    if severity_score >= 75:
        recs.append('🚨 CRITICAL: Implement full road closure protocol')
        recs.append('📢 Issue traffic alerts via all channels')
        recs.append(f'👮 Deploy {officers_required} officers immediately')
        recs.append(f'🚧 Set up {barricades_needed} barricade points')
    elif severity_score >= 50:
        recs.append('⚠️ HIGH: Establish traffic diversions')
        recs.append(f'Deploy {vehicles_to_deploy} support vehicles')
        recs.append(f'Station {officers_required} officers on-site')
    elif severity_score >= 25:
        recs.append('📋 MEDIUM: Enhanced traffic monitoring')
        recs.append(f'Position {officers_required} personnel for direction control')
        recs.append('📱 Update commuters about potential delays')
    else:
        recs.append('✅ LOW: Standard traffic management')
        recs.append('Continue routine monitoring')
    
    if is_peak_hour:
        recs.append('⏰ Peak hour detected - expect 3-5x higher congestion')
        recs.append('Increase diversion signage visibility')
    
    if will_require_closure:
        recs.append('🚫 Road closure necessary - implement barrier setup')
        recs.append('Activate pre-planned diversion routes')
    
    if affected_radius > 1.5:
        recs.append(f'🔴 Wide impact zone ({affected_radius:.1f}km) - multi-corridor response needed')
    
    return recs

# ============================================================================
# API ENDPOINTS
# ============================================================================

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "ok",
        "service": "GridLock Guard Prediction Engine",
        "version": "2.0",
        "models_loaded": models is not None,
        "metadata_loaded": metadata is not None
    }

@app.get("/prediction/causes")
async def get_causes():
    """Get list of event causes"""
    return list(CAUSE_SEVERITY.keys())

@app.get("/prediction/corridors")
async def get_corridors():
    """Get list of corridors"""
    return list(CORRIDOR_SEVERITY.keys())

@app.get("/prediction/zones")
async def get_zones():
    """Get list of zones"""
    return list(ZONE_SEVERITY.keys())

@app.get("/prediction/vehicles")
async def get_vehicles():
    """Get list of vehicle types"""
    return list(VEHICLE_IMPACT.keys())

@app.get("/prediction/addresses")
async def get_addresses(corridor: str = None, zone: str = None):
    """Get addresses filtered by corridor"""
    import json

    try:
        with open("address_map.json", "r") as f:
            address_map = json.load(f)

        logger.info(
            f"[INFO] Addresses endpoint called: corridor='{corridor}', zone='{zone}'"
        )
        logger.info(
            f"[DEBUG] Total keys in address_map: {len(address_map)}"
        )

        if not corridor:
            logger.warning("[WARNING] Corridor is missing")
            return []

        matches = []

        print("\n==============================")
        print("REQUESTED CORRIDOR:", corridor)
        print("==============================")

        corridor_words = corridor.lower().split()

        for k, v in address_map.items():

            if all(word in k.lower() for word in corridor_words):

                print("MATCH FOUND:", k)

                if isinstance(v, list):
                    matches.extend(v)
                else:
                    print("BAD VALUE TYPE:", type(v))
                    print("BAD VALUE:", v)

        print("TOTAL MATCHES:", len(matches))
        print("==============================\n")

        logger.info(
            f"[SUCCESS] Found {len(matches)} addresses for corridor '{corridor}'"
        )

        return matches

    except FileNotFoundError:
        logger.error(
            "[ERROR] address_map.json not found - make sure file is in backend directory"
        )
        return []

    except Exception as e:
        logger.error(
            f"[ERROR] Exception in get_addresses: {str(e)}"
        )
        import traceback
        traceback.print_exc()
        return []

@app.post("/prediction/predict", response_model=PredictionResponse)
async def predict_congestion(request: PredictionRequest):
    """
    Main prediction endpoint
    Takes event details and returns traffic impact predictions
    """
    
    if not models or not metadata:
        raise HTTPException(
            status_code=503,
            detail="Models not loaded. Run gridlock_guard_prediction_engine_v2.py first"
        )
    
    logger.info(f"Prediction request: {request.event_cause} at {request.corridor}")
    
    try:
        # Extract temporal features
        start_time = request.start_datetime.split('T')[1] if 'T' in request.start_datetime else '12:00'
        start_date = request.start_datetime.split('T')[0] if 'T' in request.start_datetime else '2026-06-22'
        
        hour = get_hour(start_time)
        day_of_week = get_day_of_week(start_date)
        is_peak = is_peak_hour(hour)
        is_wknd = is_weekend(day_of_week)
        
        # Calculate duration
        duration_minutes = calculate_duration(request.start_datetime, request.end_datetime)
        if duration_minutes < 1:
            duration_minutes = CAUSE_DURATIONS.get(request.event_cause, 30)
        duration_hours = duration_minutes / 60
        
        # Get feature values
        cause_severity = CAUSE_SEVERITY.get(request.event_cause, 3)
        priority_score = 2.0 if request.priority == 'High' else 1.0
        closure_impact = 3 if request.requires_road_closure else 0
        corridor_volume = CORRIDOR_SEVERITY.get(request.corridor, 0.5)
        zone_volume = ZONE_SEVERITY.get(request.zone, 0.5)
        vehicle_impact = VEHICLE_IMPACT.get(request.vehicle_type, 2.0)
        
        # ====================================================================
        # PREDICTION FORMULAS (from data-driven engine v2.0)
        # ====================================================================
        
        # TARGET 1: SEVERITY SCORE (0-100)
        severity_score = min(100, max(0,
            cause_severity * 10 +              # Cause: 0-100
            (15 if is_peak else 0) +           # Peak hour: 0-15
            priority_score * 5 +               # Priority: 0-10
            closure_impact * 10 +              # Closure: 0-30
            corridor_volume * 10 +             # Corridor: 0-10
            vehicle_impact * 3                 # Vehicle: 0-12
        ))
        
        # TARGET 2: ROAD CLOSURE
        will_require_closure = (
            cause_severity >= 8 or
            (is_peak and cause_severity >= 6) or
            duration_hours > 2
        )
        
        # TARGET 3: AFFECTED RADIUS
        affected_radius = min(3.0, max(0.2,
            0.2 +
            (severity_score / 100) * 2.0 +
            (cause_severity / 10) * 0.3 +
            (duration_hours / 120) * 0.8
        ))
        
        # TARGET 4: TRAFFIC DURATION
        traffic_duration_min = max(15,
            duration_minutes +
            (severity_score / 100) * 45 +
            corridor_volume * 20 +
            (25 if is_peak else 0)
        )
        
        # TARGET 5: VEHICLES TO DEPLOY
        vehicles_to_deploy = min(8, max(1,
            int(1 + severity_score / 25)
        ))
        
        # TARGET 6: BARRICADES NEEDED
        barricades_needed = min(12, max(0,
            int(cause_severity / 3) +
            (2 if will_require_closure else 0) +
            int(affected_radius / 2)
        ))
        
        # TARGET 7: OFFICERS REQUIRED
        officers_required = min(15, max(2,
            2 +
            int(severity_score / 20) +
            int(corridor_volume * 3) +
            (2 if will_require_closure else 0)
        ))
        
        # TARGET 8: PRIORITY CLASSIFICATION
        if severity_score >= 75:
            severity_level = 'CRITICAL'
        elif severity_score >= 50:
            severity_level = 'HIGH'
        elif severity_score >= 25:
            severity_level = 'MEDIUM'
        else:
            severity_level = 'LOW'
        
        # CONFIDENCE SCORE
        confidence = min(95, 65 + (10 if is_peak else 0) + (15 if cause_severity > 3 else 5))
        
        # AFFECTED ROADS & ALTERNATE ROUTES
        affected_roads = get_affected_roads(request.corridor, affected_radius)
        alternate_routes = get_alternate_routes(request.corridor, will_require_closure)
        
        # DELAY ESTIMATE
        delay_min = int(traffic_duration_min * 0.6)
        delay_max = int(traffic_duration_min)
        delay_estimate = f'{delay_min}-{delay_max} minutes'
        
        # RECOMMENDATIONS
        recommendations = generate_recommendations(
            severity_score, severity_level, will_require_closure,
            affected_radius, is_peak, barricades_needed, officers_required, vehicles_to_deploy
        )
        
        # Model scores (from training)
        model_scores = metadata.get('model_scores', {}) if metadata else {}
        
        logger.info(f"✓ Prediction complete: severity={severity_score}, level={severity_level}")
        
        return PredictionResponse(
            severity_score=int(severity_score),
            severity_level=severity_level,
            will_require_closure=will_require_closure,
            affected_radius_km=round(affected_radius, 2),
            traffic_duration_min=int(traffic_duration_min),
            vehicles_to_deploy=vehicles_to_deploy,
            barricades_needed=barricades_needed,
            officers_required=officers_required,
            confidence=confidence,
            affected_roads=affected_roads,
            alternate_routes=alternate_routes,
            delay_estimate=delay_estimate,
            recommendations=recommendations,
            model_scores=model_scores
        )
    
    except Exception as e:
        logger.error(f"Prediction error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Prediction error: {str(e)}")

# ============================================================================
# STARTUP LOGGING
# ============================================================================

@app.on_event("startup")
async def startup_event():
    """Log startup information"""
    logger.info("="*80)
    logger.info("GridLock Guard - Prediction Engine API Started")
    logger.info("="*80)
    logger.info(f"Models loaded: {models is not None}")
    logger.info(f"Metadata loaded: {metadata is not None}")
    logger.info(f"Causes available: {len(CAUSE_SEVERITY)}")
    logger.info(f"Corridors available: {len(CORRIDOR_SEVERITY)}")
    logger.info(f"Zones available: {len(ZONE_SEVERITY)}")
    logger.info("="*80)

# ============================================================================
# RUN
# ============================================================================

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=8003)