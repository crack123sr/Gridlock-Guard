from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import pandas as pd
import json
import numpy as np
from typing import List, Dict, Any
import pickle
import sys
import traceback

app = FastAPI(title="GridLock Guard Backend", version="1.0.0")

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Load data
try:
    with open('incidents_geojson.json', 'r') as f:
        incidents = json.load(f)
    with open('analytics.json', 'r') as f:
        analytics = json.load(f)
    df_processed = pd.read_csv('astram_processed.csv')
    print("[INFO] Data loaded successfully")
except Exception as e:
    print(f"[ERROR] Failed to load data: {e}")
    incidents, analytics, df_processed = [], {}, None

# Load ML model (if available)
model = None
model_source = None

try:
    with open('astram_demand_model.pkl', 'rb') as f:
        model = pickle.load(f)
    model_source = "astram_demand_model.pkl"
    print("[INFO] ✅ Astram-trained CatBoost model loaded")
except FileNotFoundError:
    print("[INFO] astram_demand_model.pkl not found")
    try:
        with open('catboost_model.pkl', 'rb') as f:
            model = pickle.load(f)
        model_source = "catboost_model.pkl (Round 1)"
        print("[WARNING] Using Round 1 model")
    except FileNotFoundError:
        print("[WARNING] No ML model found - will use estimation formula")
        model = None
        model_source = None

if model_source:
    print(f"[INFO] Using model: {model_source}")
else:
    print("[INFO] Using estimation formula for demand scores")


def get_cause_severity(cause: str) -> int:
    """Map event cause to severity score"""
    cause_map = {
        'accident': 5,
        'public_event': 4,
        'vip_movement': 4,
        'protest': 4,
        'procession': 4,
        'construction': 3,
        'congestion': 3,
        'water_logging': 3,
        'tree_fall': 2,
        'road_conditions': 2,
        'pot_holes': 2,
        'Debris': 2,
        'debris': 2,
        'Fog / Low Visibility': 2,
        'vehicle_breakdown': 1,
        'others': 1
    }
    return cause_map.get(cause, 1)


def generate_recommendations(incident: Dict) -> Dict:
    """Generate enforcement recommendations based on incident characteristics"""
    
    severity = incident.get('severity', 3)
    cause = incident.get('cause', 'unknown')
    requires_closure = incident.get('requires_closure', False)
    corridor = incident.get('corridor', 'Unknown')
    zone = incident.get('zone', 'Unknown Zone')
    priority = incident.get('priority', 'Low')
    
    recommendations = {
        'barricading_points': [],
        'diversion_routes': [],
        'manpower_deployment': [],
        'risk_level': 'Low'
    }
    
    # Risk level classification
    if severity >= 7 or (requires_closure and priority == 'High'):
        recommendations['risk_level'] = 'Critical'
    elif severity >= 5 or (requires_closure and priority == 'Low'):
        recommendations['risk_level'] = 'High'
    elif severity >= 3:
        recommendations['risk_level'] = 'Medium'
    
    # Barricading recommendations
    if requires_closure or cause in ['accident', 'tree_fall', 'debris', 'Debris']:
        junction = incident.get('junction', 'incident location')
        recommendations['barricading_points'] = [
            f"100m radius around {junction}",
            f"Alternative entry/exit at nearest junction"
        ]
    
    # Diversion routes
    diversion_map = {
        'Mysore Road': ['Outer Ring Road', 'Hosur Road'],
        'Bellary Road 1': ['Old Madras Road', 'Outer Ring Road North'],
        'Bellary Road 2': ['Old Madras Road', 'Tumkur Road'],
        'Tumkur Road': ['Magadi Road', 'Old Madras Road'],
        'Hosur Road': ['Mysore Road', 'Outer Ring Road'],
        'Old Madras Road': ['Bellary Road', 'ORR North'],
        'ORR North 1': ['Tumkur Road', 'Old Madras Road'],
        'Magadi Road': ['Tumkur Road', 'Mysore Road']
    }
    
    if corridor in diversion_map:
        recommendations['diversion_routes'] = diversion_map[corridor]
    else:
        recommendations['diversion_routes'] = ['Use Outer Ring Road (ORR)', 'Use alternative main roads']
    
    # Manpower deployment
    zone_station_map = {
        'Central Zone 1': ['Traffic Police Station', 'Central Zone Traffic Control'],
        'Central Zone 2': ['Central Zone Traffic Control', 'Downtown Station'],
        'North Zone 1': ['North Zone Station', 'Traffic Control North'],
        'North Zone 2': ['North Traffic Station', 'Northern Control'],
        'South Zone 1': ['South Zone Station', 'Southern Control'],
        'South Zone 2': ['South Traffic Station', 'Tech Park Control'],
        'East Zone 1': ['East Zone Station', 'Eastern Control'],
        'East Zone 2': ['East Traffic Station', 'IT Hub Control'],
        'West Zone 1': ['West Zone Station', 'Western Control'],
        'West Zone 2': ['West Traffic Station', 'Airport Control']
    }
    
    if recommendations['risk_level'] == 'Critical':
        deployed_stations = zone_station_map.get(zone, ['Nearest Police Station', 'Nearest Traffic Control'])
        recommendations['manpower_deployment'] = [
            f"Deploy {deployed_stations[0]}: 2 traffic units + 1 supervisor",
            f"Alert {deployed_stations[1]}: Standby mode",
            "Contact emergency services (Ambulance on standby)",
            "Notify commuters via traffic alerts"
        ]
    elif recommendations['risk_level'] == 'High':
        deployed_station = zone_station_map.get(zone, ['Nearest Police Station'])[0]
        recommendations['manpower_deployment'] = [
            f"Deploy {deployed_station}: 1 traffic unit",
            "Monitor situation closely",
            "Prepare diversion plans"
        ]
    else:
        recommendations['manpower_deployment'] = [
            "Monitor via CCTV",
            "Regular patrol check-in"
        ]
    
    return recommendations


def calculate_demand_score(incident: Dict) -> float:
    """Calculate traffic demand score using ML model or estimation formula"""
    try:
        if model:
            try:
                # Get safe values with defaults
                hour = incident.get('hour', 12)
                
                # Clamp hour to valid range
                if not isinstance(hour, int) or hour < 0 or hour > 23:
                    hour = 12
                
                is_peak = 1 if hour in [5,6,7,8,9,17,18,19,20,21,22] else 0
                
                features_dict = {
                    'hour': hour,
                    'day_of_week': pd.Timestamp.now().dayofweek,
                    'month': pd.Timestamp.now().month,
                    'is_peak_hour': is_peak,
                    'duration_minutes': float(incident.get('duration_mins', 30)),
                    'priority_encoded': 2 if incident.get('priority') == 'High' else 1,
                    'cause_severity': get_cause_severity(incident.get('cause', 'others')),
                    'requires_closure_flag': 1 if incident.get('requires_closure', False) else 0,
                    'corridor_incident_density': float(incident.get('corridor_incident_count', 10)),
                    'zone_incident_density': float(incident.get('zone_incident_count', 15)),
                    'latitude_normalized': (float(incident.get('lat', 12.97)) - 12.8) / (13.2 - 12.8),
                    'longitude_normalized': (float(incident.get('lng', 77.59)) - 77.3) / (77.7 - 77.3),
                    'is_active': int(incident.get('is_active', 1)),
                    'event_type': str(incident.get('event_type', 'unknown')),
                    'event_cause': str(incident.get('cause', 'others')),
                    'priority': str(incident.get('priority', 'Low')),
                    'status': str(incident.get('status', 'active')),
                    'zone': str(incident.get('zone', 'Unknown Zone'))
                }
                
                features_df = pd.DataFrame([features_dict])
                predicted_demand = float(model.predict(features_df)[0])
                
                # Clamp to 0-100 range
                predicted_demand = max(0, min(100, predicted_demand))
                
                print(f"[SUCCESS] ML Model prediction: {predicted_demand:.2f}")
                return predicted_demand
                
            except Exception as e:
                print(f"[WARNING] ML prediction failed: {str(e)}")
                print(f"[DEBUG] Traceback: {traceback.format_exc()}")
                # Fall through to estimation formula
                raise
        else:
            raise Exception("No model loaded")
            
    except Exception as e:
        # Fallback: Estimation formula
        try:
            severity = float(incident.get('severity', 3))
            hour = incident.get('hour', 12)
            corridor_count = float(incident.get('corridor_incident_count', 10))
            
            is_peak = 1 if (isinstance(hour, int) and hour in [5,6,7,8,9,17,18,19,20,21,22]) else 0
            
            base_demand = severity * 8
            corridor_factor = 1.2 if corridor_count > 50 else 1.0
            peak_hour_factor = 1.3 if is_peak else 1.0
            
            predicted_demand = float(base_demand * corridor_factor * peak_hour_factor)
            
            # Clamp to 0-100 range
            predicted_demand = max(0, min(100, predicted_demand))
            
            print(f"[INFO] Using estimation formula: {predicted_demand:.2f}")
            return predicted_demand
            
        except Exception as e2:
            print(f"[ERROR] Even estimation formula failed: {str(e2)}")
            # Last resort: simple calculation
            severity = float(incident.get('severity', 3))
            return min(100, severity * 10)


# Pydantic models
class IncidentDetailRequest(BaseModel):
    incident_id: str

class RecommendationRequest(BaseModel):
    incident_id: str


# Routes
@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "GridLock Guard Backend",
        "model_loaded": model is not None,
        "model_source": model_source or "estimation formula"
    }


@app.get("/analytics")
def get_analytics() -> Dict[str, Any]:
    """Get dashboard analytics"""
    return analytics


@app.get("/incidents")
def get_all_incidents(
    active_only: bool = False,
    high_priority_only: bool = False,
    limit: int = 500
) -> List[Dict]:
    """Get incidents with optional filters"""
    filtered = incidents[:limit]
    
    if active_only:
        filtered = [i for i in filtered if i.get('is_active') == 1]
    
    if high_priority_only:
        filtered = [i for i in filtered if i.get('priority') == 'High']
    
    return filtered


@app.get("/incidents/{incident_id}")
def get_incident_detail(incident_id: str) -> Dict:
    """Get detailed information for a specific incident"""
    for incident in incidents:
        if incident.get('id') == incident_id:
            return incident
    raise HTTPException(status_code=404, detail="Incident not found")


@app.get("/incidents/{incident_id}/recommendations")
def get_recommendations(incident_id: str) -> Dict:
    """Get enforcement recommendations for an incident"""
    try:
        print(f"\n[INFO] Processing recommendations for incident: {incident_id}")
        
        # Find incident
        incident = None
        for i in incidents:
            if i.get('id') == incident_id:
                incident = i
                break
        
        if not incident:
            print(f"[ERROR] Incident {incident_id} not found")
            raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
        
        print(f"[INFO] Found incident: {incident.get('cause')} in {incident.get('corridor')}")
        
        # Generate recommendations
        recommendations = generate_recommendations(incident)
        print(f"[INFO] Generated recommendations with risk level: {recommendations['risk_level']}")
        
        # Calculate demand score
        try:
            predicted_demand = calculate_demand_score(incident)
            recommendations['predicted_demand_score'] = predicted_demand
            print(f"[INFO] Predicted demand score: {predicted_demand:.2f}")
        except Exception as e:
            print(f"[ERROR] Failed to calculate demand score: {str(e)}")
            recommendations['predicted_demand_score'] = 50.0  # Default fallback
            recommendations['prediction_error'] = str(e)
        
        # Add incident info
        recommendations['incident'] = incident
        
        print(f"[SUCCESS] Recommendations completed for {incident_id}")
        return recommendations
        
    except HTTPException:
        raise
    except Exception as e:
        print(f"[ERROR] Unexpected error in get_recommendations: {str(e)}")
        print(f"[DEBUG] {traceback.format_exc()}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate recommendations: {str(e)}"
        )


@app.get("/heatmap-data")
def get_heatmap_data() -> List[List]:
    """Get data for heatmap visualization [lat, lng, intensity]"""
    heatmap_points = []
    for incident in incidents:
        try:
            intensity = float(incident.get('severity', 3)) / 10.0
            intensity = max(0, min(1, intensity))  # Clamp to 0-1
            heatmap_points.append([
                float(incident.get('lat', 12.97)),
                float(incident.get('lng', 77.59)),
                intensity
            ])
        except Exception as e:
            print(f"[WARNING] Failed to process heatmap point: {e}")
            continue
    
    return heatmap_points


@app.get("/corridors/{corridor_name}")
def get_corridor_incidents(corridor_name: str) -> List[Dict]:
    """Get all incidents on a specific corridor"""
    return [i for i in incidents if i.get('corridor') == corridor_name]


@app.get("/zones/{zone_name}")
def get_zone_incidents(zone_name: str) -> List[Dict]:
    """Get all incidents in a specific zone"""
    return [i for i in incidents if i.get('zone') == zone_name]


@app.get("/filters/corridors")
def get_corridor_list() -> List[str]:
    """Get list of all unique corridors"""
    corridors = set()
    for i in incidents:
        corridor = i.get('corridor', 'Non-corridor')
        if corridor and corridor != 'Non-corridor':
            corridors.add(corridor)
    return sorted(list(corridors))


@app.get("/filters/zones")
def get_zone_list() -> List[str]:
    """Get list of all unique zones"""
    zones = set()
    for i in incidents:
        zone = i.get('zone', 'Unknown Zone')
        if zone and zone != 'Unknown Zone':
            zones.add(zone)
    return sorted(list(zones))


@app.get("/filters/causes")
def get_cause_list() -> List[str]:
    """Get list of all event causes"""
    causes = set()
    for i in incidents:
        cause = i.get('cause', 'others')
        if cause:
            causes.add(cause)
    return sorted(list(causes))


if __name__ == "__main__":
    import uvicorn
    print("\n" + "="*70)
    print("🚀 Starting GridLock Guard Backend")
    print("="*70)
    print(f"Model Status: {model_source or 'Using estimation formula'}")
    print(f"Data Loaded: {len(incidents)} incidents")
    print("Server: http://0.0.0.0:8000")
    print("="*70 + "\n")
    
    uvicorn.run(app, host="0.0.0.0", port=8000)