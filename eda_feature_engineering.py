import pandas as pd
import numpy as np
import json
from datetime import datetime

# Load raw data
df = pd.read_csv('Astram event data_anonymized - Astram event data_anonymizedb40ac87.csv')

print("[INFO] Dataset loaded:", df.shape)

# Parse datetimes
df['start_datetime'] = pd.to_datetime(df['start_datetime'], utc=True, errors='coerce')
df['closed_datetime'] = pd.to_datetime(df['closed_datetime'], utc=True, errors='coerce')
df['created_date'] = pd.to_datetime(df['created_date'], utc=True, errors='coerce')



# Temporal features
df['hour'] = df['start_datetime'].dt.hour
df['hour'] = df['hour'].fillna(-1)
df['day_of_week'] = df['start_datetime'].dt.day_name()
df['month'] = df['start_datetime'].dt.month
df['is_peak_hour'] = df['hour'].isin([5,6,7,8,19,20,21,22]).astype(int)  # Morning & evening rush

# Duration in minutes
df['duration_mins'] = (df['closed_datetime'] - df['start_datetime']).dt.total_seconds() / 60
df['duration_mins'] = df['duration_mins'].clip(lower=0)  # Remove negative durations
df['duration_mins'].fillna(df['duration_mins'].median(), inplace=True)

# Severity scoring engine
priority_map = {'High': 2, 'Low': 1}
cause_severity = {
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
    'vehicle_breakdown': 1,
    'Debris': 2,
    'debris': 2,
    'Fog / Low Visibility': 2,
    'test_demo': 0,
    'others': 1
}

df['priority_score'] = df['priority'].map(priority_map).fillna(1)
df['cause_score'] = df['event_cause'].map(cause_severity).fillna(1)
df['road_closure_score'] = df['requires_road_closure'].astype(int) * 3
df['severity_score'] = (df['priority_score'] + df['cause_score'] + df['road_closure_score']).astype(int)

# Hotspot density features
corridor_density = df['corridor'].value_counts().to_dict()
zone_density = df['zone'].value_counts().to_dict()
df['corridor_incident_count'] = df['corridor'].map(corridor_density).fillna(1)
df['zone_incident_count'] = df['zone'].map(zone_density).fillna(1)

# Active incident flag
df['is_active'] = (df['status'] == 'active').astype(int)

# Clean missing values
df['junction'].fillna('Unknown Junction', inplace=True)
df['zone'].fillna('Unknown Zone', inplace=True)
df['description'].fillna('No description', inplace=True)

# Select features for API
features_for_api = [
    'id', 'latitude', 'longitude', 'address', 'event_type', 'event_cause',
    'priority', 'requires_road_closure', 'status', 'corridor', 'zone', 'junction',
    'start_datetime', 'closed_datetime', 'police_station',
    'hour', 'day_of_week', 'is_peak_hour', 'severity_score',
    'duration_mins', 'corridor_incident_count', 'zone_incident_count', 'is_active'
]

df_processed = df[features_for_api].copy()

# Prepare GeoJSON for map
incidents = []
for idx, row in df_processed.iterrows():
    incidents.append({
        'id': str(row['id']),
        'lat': float(row['latitude']),
        'lng': float(row['longitude']),
        'cause': str(row['event_cause']),
        'priority': str(row['priority']),
        'severity': int(row['severity_score']),
        'corridor': str(row['corridor']),
        'zone': str(row['zone']),
        'junction': str(row['junction']),
        'address': str(row['address']),
        'status': str(row['status']),
        'hour': int(row['hour']),
        'duration_mins': float(row['duration_mins']),
        'requires_closure': bool(row['requires_road_closure']),
        'is_active': int(row['is_active'])
    })

# Save processed data
df_processed.to_csv('astram_processed.csv', index=False)
with open('incidents_geojson.json', 'w') as f:
    json.dump(incidents, f)

# Analytics summary
analytics = {
    'total_incidents': len(df),
    'active_incidents': int(df_processed['is_active'].sum()),
    'high_priority_count': int((df_processed['priority'] == 'High').sum()),
    'road_closures': int(df_processed['requires_road_closure'].sum()),
    'top_corridors': df_processed['corridor'].value_counts().head(10).to_dict(),
    'top_zones': df_processed['zone'].value_counts().to_dict(),
    'event_causes': df_processed['event_cause'].value_counts().to_dict(),
    'hourly_distribution': df_processed['hour'].value_counts().sort_index().to_dict(),
    'severity_distribution': {
        'low': int((df_processed['severity_score'] <= 3).sum()),
        'medium': int((df_processed['severity_score'].isin([4,5])).sum()),
        'high': int((df_processed['severity_score'] >= 6).sum())
    }
}

with open('analytics.json', 'w') as f:
    json.dump(analytics, f, indent=2)

print("[SUCCESS] Feature engineering complete!")
print(f"  - Processed {len(df_processed)} incidents")
print(f"  - Active incidents: {analytics['active_incidents']}")
print(f"  - High severity: {analytics['severity_distribution']['high']}")
print(f"  - Files created: astram_processed.csv, incidents_geojson.json, analytics.json")
